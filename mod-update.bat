@echo off
REM Update the current opencpn-libs submodule linkage and optionally commit it
setlocal

if /i "%~1"=="-h" goto help
if /i "%~1"=="-help" goto help

git submodule update --remote --merge opencpn-libs

echo.
set "DO_COMMIT="
set /p "DO_COMMIT=Commit updated opencpn-libs linkage? (y/N): "
if /i not "%DO_COMMIT%"=="y" (
    echo Commit skipped.
    goto end
)

git add opencpn-libs
git commit -m "Update opencpn-libs submodule"

echo.
echo This will now need to be pushed to make it available to CircleCI builds in the cloud.
set "DO_PUSH="
set /p "DO_PUSH=Push to origin master? (y/N): "
if /i "%DO_PUSH%"=="y" (
    git push origin master
) else (
    echo Push skipped.
)
goto end

:help
echo Will update opencpn-libs current branch to latest version.
echo You will be prompted whether to commit the updated linkage.

:end
REM opencpn-libs linkage and files updated
endlocal
