@echo off
chcp 65001 >nul
title QQ Mail Manager

echo ============================================
echo   QQ Mail Manager - 邮箱管理器
echo ============================================
echo.
echo   [1] 启动 Web 界面 (推荐)
echo   [2] 命令行: 获取邮件
echo   [3] 命令行: 一键运行
echo   [4] 安装依赖
echo   [0] 退出
echo.
set /p choice="请选择 [0-4]: "

if "%choice%"=="1" (
    echo.
    echo 正在启动 Web 界面...
    echo 浏览器将打开 http://localhost:8501
    echo 按 Ctrl+C 停止服务
    echo.
    streamlit run email_manager\web_ui.py
) else if "%choice%"=="2" (
    set /p subject="主题过滤 (可选): "
    set /p since="起始日期 (如 2026-04-01, 可选): "
    python -m email_manager fetch --subject "%subject%" --since "%since%"
) else if "%choice%"=="3" (
    set /p subject="主题过滤 (可选): "
    set /p since="起始日期 (如 2026-04-01, 可选): "
    set /p output="输出路径 [./output/report.xlsx]: "
    if "%output%"=="" set output=./output/report.xlsx
    python -m email_manager run --subject "%subject%" --since "%since%" --output "%output%"
) else if "%choice%"=="4" (
    echo 正在安装依赖...
    pip install -r requirements.txt
) else if "%choice%"=="0" (
    exit
) else (
    echo 无效选择
    pause
)

pause
