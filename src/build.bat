@echo off
echo 正在打包 EyesProtect...
pyinstaller --clean EyesProtect.spec
echo.
echo 打包完成！可执行文件位于 dist\EyesProtect.exe
pause

