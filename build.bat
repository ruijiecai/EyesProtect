@echo off
echo 正在打包 EyesProtcet...
pyinstaller -F -w -i favicon.ico -n EyesProtcet auto_lock_gui.py
echo.
echo 打包完成！可执行文件位于 dist\EyesProtcet.exe
pause

