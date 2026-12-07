$ErrorActionPreference = "Stop"
$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")
$lnkPath = Join-Path $desktop "科研小助手.lnk"
$lnk = $ws.CreateShortcut($lnkPath)
$exeIcon = "D:\my harness\dist\若叶睦助手（网页版）\科研小助手.exe"
if (-not (Test-Path -LiteralPath $exeIcon -PathType Leaf)) {
    throw "找不到已打包的科研小助手：$exeIcon"
}
$lnk.TargetPath = $exeIcon
$lnk.Arguments = ''
$lnk.WorkingDirectory = Split-Path -Parent $exeIcon
$lnk.IconLocation = if (Test-Path -LiteralPath $exeIcon) { "$exeIcon,0" } else { "D:\my harness\assets\assistant.ico,0" }
$lnk.Description = "科研小助手 · AI 研究助理（论文库 / 问答 / 翻译 / 综述）"
$lnk.Save()
Write-Output "created: $lnkPath"
