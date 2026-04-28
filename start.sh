#!/usr/bin/env bash
set -e

echo "============================================"
echo "  QQ Mail Manager - 邮箱管理器"
echo "============================================"
echo
echo "  [1] 启动 Web 界面 (推荐)"
echo "  [2] 命令行: 获取邮件"
echo "  [3] 命令行: 一键运行"
echo "  [4] 安装依赖"
echo "  [0] 退出"
echo

read -rp "请选择 [0-4]: " choice

case "$choice" in
    1)
        echo
        echo "正在启动 Web 界面..."
        echo "浏览器将打开 http://localhost:8501"
        echo "按 Ctrl+C 停止服务"
        echo
        streamlit run email_manager/web_ui.py
        ;;
    2)
        read -rp "主题过滤 (可选): " subject
        read -rp "起始日期 (如 2026-04-01, 可选): " since
        args=""
        [[ -n "$subject" ]] && args="$args --subject '$subject'"
        [[ -n "$since" ]] && args="$args --since '$since'"
        python -m email_manager fetch $args
        ;;
    3)
        read -rp "主题过滤 (可选): " subject
        read -rp "起始日期 (如 2026-04-01, 可选): " since
        read -rp "输出路径 [./output/report.xlsx]: " output
        output=${output:-./output/report.xlsx}
        args="--output '$output'"
        [[ -n "$subject" ]] && args="$args --subject '$subject'"
        [[ -n "$since" ]] && args="$args --since '$since'"
        python -m email_manager run $args
        ;;
    4)
        echo "正在安装依赖..."
        pip install -r requirements.txt
        ;;
    0)
        exit 0
        ;;
    *)
        echo "无效选择"
        ;;
esac
