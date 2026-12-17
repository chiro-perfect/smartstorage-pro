$ErrorActionPreference = "Stop"

python -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --name "SmartStorage-Pro" `
  --icon ".\logo.ico" `
  --add-data ".\logo.ico;." `
  --collect-all customtkinter `
  --collect-all darkdetect `
  ".\nettoyeur_pc.py"

Write-Host "Build terminé : .\dist\SmartStorage-Pro.exe"
