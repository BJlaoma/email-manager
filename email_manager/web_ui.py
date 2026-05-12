"""Streamlit web UI for Email Manager."""

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

# 确保项目根目录在 sys.path 中，支持从任意目录启动
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import streamlit as st
import pandas as pd
import yaml

from email_manager.config import load_config, save_config, init_config_interactive, PROVIDER_PRESETS
from email_manager.imap_client import IMAPClient
from email_manager.email_parser import parse_raw_email
from email_manager.filters import filter_emails
from email_manager.attachments import download_attachments
from email_manager.scoring import ScoringEngine, load_rules_from_config
from email_manager.exporter import export_to_excel

st.set_page_config(
    page_title="Email Manager",
    page_icon="📧",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Session state init ──────────────────────────────────────────
defaults = {
    "emails": [],
    "scored_emails": [],
    "attachments_dir": "./downloads",
    "connected": False,
    "client": None,
    "last_fetch_info": "",
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


def _client():
    if st.session_state.client is None:
        st.error("Not connected. Configure IMAP settings in sidebar first.")
        return None
    return st.session_state.client


# ── Sidebar: Connection ─────────────────────────────────────────
with st.sidebar:
    st.header("🔗 邮箱连接")

    # Provider selector
    provider_names = {k: v["name"] for k, v in PROVIDER_PRESETS.items()}
    config_source = st.radio("配置来源", ["从配置文件加载", "手动输入"],
                             horizontal=True, label_visibility="collapsed")

    if config_source == "从配置文件加载":
        config_path = st.text_input("配置文件路径 (留空使用默认)", "")
        try:
            cfg = load_config(config_path or None)
            imap_cfg = cfg["imap"]
            saved_provider = cfg.get("provider", "other")
        except Exception:
            imap_cfg = {"server": "imap.qq.com", "port": 993, "username": "",
                        "authorization_code": "", "timeout_seconds": 30, "max_retries": 3}
            saved_provider = "other"

        username = imap_cfg.get("username", "")
        auth_code = imap_cfg.get("authorization_code", "")
        server = imap_cfg.get("server", "imap.qq.com")
        port = imap_cfg.get("port", 993)

        with st.expander("IMAP 设置"):
            provider_key = st.selectbox(
                "邮箱提供商", list(provider_names.keys()),
                index=list(provider_names.keys()).index(saved_provider) if saved_provider in provider_names else 0,
                format_func=lambda k: provider_names[k])
            preset = PROVIDER_PRESETS[provider_key]
            server = st.text_input("服务器", preset["imap_server"] if not imap_cfg.get("server") else server)
            port = st.number_input("端口", 25, 993, port)
            username = st.text_input("邮箱地址", username, placeholder="your@example.com")
            auth_code = st.text_input(
                preset["auth_label"], auth_code, type="password",
                placeholder=preset["auth_hint"])
    else:
        provider_key = st.selectbox(
            "邮箱提供商", list(provider_names.keys()),
            format_func=lambda k: provider_names[k])
        preset = PROVIDER_PRESETS[provider_key]
        server = st.text_input("服务器", preset["imap_server"])
        port = st.number_input("端口", 25, 993, preset["imap_port"])
        username = st.text_input("邮箱地址", "", placeholder="your@example.com")
        auth_code = st.text_input(
            preset["auth_label"], "", type="password",
            placeholder=preset["auth_hint"])

    c1, c2 = st.columns(2)
    if c1.button("连接", use_container_width=True):
        if not username or not auth_code:
            st.error("请输入邮箱地址和密码/授权码")
        else:
            with st.spinner("连接中..."):
                try:
                    client = IMAPClient({
                        "imap": {
                            "server": server, "port": port,
                            "username": username,
                            "authorization_code": auth_code,
                            "timeout_seconds": 30, "max_retries": 2,
                        }
                    })
                    client.connect()
                    folders = client.get_folder_list()
                    st.session_state.client = client
                    st.session_state.connected = True
                    st.session_state.folders = folders
                    st.success(f"已连接 — {len(folders)} 个文件夹")
                except Exception as e:
                    st.error(f"连接失败: {e}")

    if c2.button("断开", use_container_width=True):
        if st.session_state.client:
            st.session_state.client.disconnect()
        st.session_state.client = None
        st.session_state.connected = False
        st.info("已断开")

    st.divider()

    st.header("📁 附件设置")
    st.session_state.attachments_dir = st.text_input(
        "下载目录", st.session_state.attachments_dir)
    size_limit = st.number_input("附件大小上限 (MB)", 1, 2000, 500)
    dedup = st.checkbox("SHA256 去重", True)
    subdir_date = st.checkbox("按月份创建子目录", True)

    st.divider()
    st.caption("配置文件保存在 ~/.email-manager/config.yaml")


# ── Main area tabs ──────────────────────────────────────────────
tab_fetch, tab_score, tab_export = st.tabs(["📬 获取邮件", "📊 评分规则", "📋 导出报告"])

# ── Tab 1: Fetch ────────────────────────────────────────────────
with tab_fetch:
    col1, col2, col3 = st.columns(3)
    with col1:
        folder = st.selectbox("文件夹", st.session_state.get("folders", ["INBOX"]))
    with col2:
        since = st.date_input("起始日期", datetime.now() - timedelta(days=30))
    with col3:
        before = st.date_input("截止日期", datetime.now())

    col4, col5, col6 = st.columns(3)
    with col4:
        subject_pat = st.text_input("主题正则", "", placeholder="例如: 实验报告|每日汇总")
    with col5:
        sender_pat = st.text_input("发件人正则", "", placeholder="例如: @company.com")
    with col6:
        body_pat = st.text_input("正文关键词", "", placeholder="例如: PASS|合格")

    col7, col8, col9 = st.columns(3)
    with col7:
        limit = st.number_input("最多获取", 10, 1000, 100)
    with col8:
        unread_only = st.checkbox("仅未读")
    with col9:
        allowed_ext = st.text_input("允许的附件扩展名", ".pdf,.xlsx,.docx,.zip")

    if st.button("🔍 获取邮件", type="primary", use_container_width=True):
        client = _client()
        if client is None:
            st.stop()

        with st.spinner("搜索邮件..."):
            try:
                uids = client.search_uids(
                    folder=folder, subject_pattern=subject_pat,
                    sender_pattern=sender_pat,
                    since=datetime.combine(since, datetime.min.time()) if since else None,
                    before=datetime.combine(before, datetime.max.time()) if before else None,
                    unread_only=unread_only, limit=limit,
                )
            except Exception as e:
                st.error(f"搜索失败: {e}")
                uids = []

        if not uids:
            st.warning("未找到匹配的邮件")
        else:
            emails = []
            progress = st.progress(0, f"获取 {len(uids)} 封邮件...")
            for i, uid in enumerate(uids):
                try:
                    raw = client.fetch_raw(uid, folder)
                    email = parse_raw_email(raw, uid)
                    emails.append(email)
                except Exception as e:
                    st.toast(f"UID {uid} 获取失败: {e}", icon="⚠️")
                progress.progress((i + 1) / len(uids))

            emails = filter_emails(emails, body_pat=body_pat,
                                   since=datetime.combine(since, datetime.min.time()) if since else None,
                                   before=datetime.combine(before, datetime.max.time()) if before else None)

            st.session_state.emails = emails
            since_str = since.strftime('%Y-%m-%d') if since else '不限'
            before_str = before.strftime('%Y-%m-%d') if before else '不限'
            st.session_state.last_fetch_info = f"{folder} — {len(emails)} 封 ({since_str} ~ {before_str})"
            progress.empty()
            st.success(f"获取完成: {len(emails)} 封邮件")

    # Display email list
    emails = st.session_state.emails
    if emails:
        st.subheader(f"邮件列表 ({len(emails)})")
        st.caption(st.session_state.last_fetch_info)

        rows = []
        for e in emails:
            rows.append({
                "UID": e.uid,
                "日期": e.date.strftime("%m-%d %H:%M") if e.date else "?",
                "发件人": e.sender_name or e.sender,
                "主题": e.subject[:80],
                "附件": len(e.attachments),
                "附件名": ", ".join(a.filename[:20] for a in e.attachments[:3]),
                "正文预览": e.body_text[:100],
                "选择": False,
            })
        df = pd.DataFrame(rows)
        edited = st.data_editor(
            df, use_container_width=True, height=400,
            column_config={
                "选择": st.column_config.CheckboxColumn("选择"),
                "正文预览": st.column_config.TextColumn("正文预览", width="medium"),
            },
            hide_index=True,
            key="email_table",
        )

        selected_uids = edited[edited["选择"]]["UID"].tolist()

        dl_col1, dl_col2 = st.columns([2, 1])
        with dl_col1:
            if st.button("📎 下载选中邮件附件", disabled=not selected_uids):
                client = _client()
                if client is None:
                    st.stop()

                to_download = [e for e in emails if e.uid in selected_uids]
                exts = [x.strip().lower() for x in allowed_ext.split(",") if x.strip()] if allowed_ext else None
                if exts:
                    exts = [e if e.startswith(".") else f".{e}" for e in exts]

                with st.spinner(f"下载 {len(to_download)} 封邮件的附件..."):
                    download_attachments(
                        client, to_download,
                        output_dir=st.session_state.attachments_dir,
                        allowed_extensions=exts,
                        dedup_by_hash=dedup,
                        max_size_mb=size_limit,
                        subdir_by_date=subdir_date,
                    )
                saved = sum(len(e.saved_paths) for e in to_download)
                st.success(f"完成 — {saved} 个附件保存到 {st.session_state.attachments_dir}")
                st.rerun()

        with dl_col2:
            if st.button("📎 下载全部附件"):
                client = _client()
                if client is None:
                    st.stop()

                exts = [x.strip().lower() for x in allowed_ext.split(",") if x.strip()] if allowed_ext else None
                if exts:
                    exts = [e if e.startswith(".") else f".{e}" for e in exts]

                with st.spinner(f"下载 {len(emails)} 封邮件的附件..."):
                    download_attachments(
                        client, emails,
                        output_dir=st.session_state.attachments_dir,
                        allowed_extensions=exts,
                        dedup_by_hash=dedup,
                        max_size_mb=size_limit,
                        subdir_by_date=subdir_date,
                    )
                saved = sum(len(e.saved_paths) for e in emails)
                st.success(f"完成 — {saved} 个附件")
                st.rerun()

        # Show email detail on click
        st.divider()
        st.subheader("📧 邮件预览")
        detail_uid = st.selectbox("选择邮件查看详情", [""] + [e.uid for e in emails],
                                  format_func=lambda u: next(
                                      (f"{e.date.strftime('%m-%d %H:%M') if e.date else '?'} | {e.subject[:60]}"
                                       for e in emails if e.uid == u), u))
        if detail_uid:
            email = next(e for e in emails if e.uid == detail_uid)
            st.markdown(f"**发件人:** {email.sender_name} ({email.sender})")
            st.markdown(f"**日期:** {email.date}")
            st.markdown(f"**主题:** {email.subject}")
            with st.expander("正文", expanded=False):
                st.text(email.body_text[:3000])
            with st.expander("调试: HTML原文 / 超大附件检测", expanded=False):
                st.caption(f"body_text 长度: {len(email.body_text)}")
                st.caption(f"body_html 长度: {len(email.body_html)}")
                has_link = "ftnExs_download" in email.body_text or "ftnExs_download" in email.body_html
                st.caption(f"含下载链接: {has_link}")
                if email.body_html:
                    st.text(email.body_html[:3000])
            if email.attachments:
                st.markdown("**附件:**")
                for a in email.attachments:
                    if a.part_index == -1 and a.content_id.startswith("http"):
                        # QQ 超大附件下载链接
                        size_mb = a.size_bytes / (1024*1024) if a.size_bytes else 0
                        st.markdown(
                            f"- 📎 `{a.filename}` ({size_mb:.1f}MB) "
                            f"[打开下载页面]({a.content_id})"
                        )
                    else:
                        st.markdown(f"- `{a.filename}` ({a.content_type}, {a.size_bytes:,} bytes)")
            if email.saved_paths:
                st.markdown("**已下载:**")
                for p in email.saved_paths:
                    st.markdown(f"- `{p}`")


# ── Tab 2: Score ────────────────────────────────────────────────
with tab_score:
    st.subheader("评分规则配置")

    rules_source = st.radio("规则来源", ["使用配置文件中的规则", "在页面编辑规则"],
                            horizontal=True, label_visibility="collapsed")

    if rules_source == "使用配置文件中的规则":
        cfg = load_config()
        scoring_cfg = cfg.get("scoring", {})
        rules = load_rules_from_config(scoring_cfg)
        if rules:
            st.info(f"已从配置文件加载 {len(rules)} 条规则")
            st.json(rules)
        else:
            st.warning("配置文件中无评分规则。添加规则到 config.yaml 的 scoring.rules 部分。")
    else:
        st.markdown("**规则编辑器** — 编辑后点击「保存并评分」")
        default_rules = """rules:
  - name: "passed"
    type: keyword
    field: body
    keywords: ["PASS", "合格", "通过"]
    match_mode: any
    score: 30
    required: true

  - name: "on_time"
    type: time_compliance
    field: date
    expected_hour_start: 8
    expected_hour_end: 18
    expected_weekdays: [0, 1, 2, 3, 4]
    score: 20

  - name: "has_attachment"
    type: attachment_count
    field: attachments
    min: 1
    expected_extensions: [".pdf", ".xlsx", ".docx"]
    score: 10"""
        rules_yaml = st.text_area("YAML 规则", default_rules, height=300)

    threshold = st.slider("最低总分阈值", 0, 100, 0)

    col_a, col_b = st.columns([1, 3])
    with col_a:
        if st.button("📊 执行评分", type="primary", use_container_width=True):
            emails = st.session_state.emails
            if not emails:
                st.warning("请先在「获取邮件」标签页获取邮件")
            else:
                if rules_source == "在页面编辑规则":
                    try:
                        parsed = yaml.safe_load(rules_yaml)
                        rules = parsed.get("rules", [])
                    except yaml.YAMLError as e:
                        st.error(f"YAML 解析错误: {e}")
                        st.stop()
                else:
                    rules = load_rules_from_config(load_config().get("scoring", {}))

                if not rules:
                    st.warning("无评分规则")
                else:
                    engine = ScoringEngine(rules)
                    scored = engine.score_all(emails, threshold)
                    st.session_state.scored_emails = scored
                    st.success(f"评分完成: {len(scored)}/{len(emails)} 封通过阈值")

    with col_b:
        if st.button("📄 查看评分预览", disabled=not st.session_state.scored_emails):
            pass  # 下方会自动显示

    # Show scored results
    scored = st.session_state.scored_emails
    if scored:
        st.subheader(f"评分结果 ({len(scored)} 封)")

        chart_data = pd.DataFrame({
            "总分": [s.total_score for s in scored],
            "主题": [s.email.subject[:40] for s in scored],
        }).sort_values("总分", ascending=False)
        st.bar_chart(chart_data, x="主题", y="总分", height=250)

        score_rows = []
        for s in scored:
            score_rows.append({
                "日期": s.email.date.strftime("%m-%d %H:%M") if s.email.date else "",
                "发件人": s.email.sender_name,
                "主题": s.email.subject[:60],
                "总分": s.total_score,
                "详情": "\n".join(f"{k}: {v}分" for k, v in s.scores.items()),
            })
        st.dataframe(pd.DataFrame(score_rows), use_container_width=True, height=400, hide_index=True)


# ── Tab 3: Export ───────────────────────────────────────────────
with tab_export:
    st.subheader("导出 Excel 报告")

    export_cols = [
        "date", "sender_name", "sender", "subject", "body_preview",
        "attachment_count", "attachment_names", "total_score", "score_detail",
    ]
    selected_cols = st.multiselect("选择导出列", export_cols, default=export_cols[:8])

    output_path = st.text_input("输出路径", "./output/report.xlsx")

    if st.button("📋 导出 Excel", type="primary", disabled=not st.session_state.scored_emails):
        scored = st.session_state.scored_emails
        if not scored:
            st.warning("没有评分数据。请先在「评分规则」标签页评分。")
        else:
            with st.spinner("生成 Excel..."):
                export_to_excel(scored, output_path, columns=selected_cols)
            st.success(f"已导出到 {os.path.abspath(output_path)}")

            # Provide download button
            if os.path.exists(output_path):
                with open(output_path, "rb") as f:
                    st.download_button(
                        "⬇ 下载文件",
                        f,
                        file_name=os.path.basename(output_path),
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )

    st.divider()
    st.subheader("📊 统计概览")
    if scored := st.session_state.scored_emails:
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("邮件数", len(scored))
        m2.metric("平均分", f"{sum(s.total_score for s in scored) / len(scored):.1f}")
        m3.metric("最高分", max(s.total_score for s in scored))
        m4.metric("最低分", min(s.total_score for s in scored))
        m5.metric("≥60分", sum(1 for s in scored if s.total_score >= 60))
    else:
        st.caption("暂无数据。完成流程: 获取邮件 → 评分 → 导出")
