@"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe" --help 2>&1 | findstr /i "server version" & exit /b
@echo MySQL not responding & exit /b 1
@" > "%TEMP%\mysql_check.bat"
call "%TEMP%\mysql_check.bat"