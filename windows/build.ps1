# Fabrique windows\dist\Flow-2.0.exe (un seul fichier, sans Python à installer).
# Lancé par GitHub Actions ; marche aussi sur un PC Windows avec Python 3.12.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
python -m pip install --disable-pip-version-check -q -r requirements.txt
# Interface UI Automation générée d'avance (sinon comtypes la fabrique au 1er lancement).
python -c "import comtypes.client as c; c.GetModule('UIAutomationCore.dll'); from comtypes.gen import UIAutomationClient; print('UIA ok')"
python -c "from PIL import Image; Image.open('icon.png').save('icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
pyinstaller --noconfirm --clean --onefile --windowed --name "Flow-2.0" `
  --icon icon.ico --add-data "icon.png;." --add-data "icon.ico;." `
  --hidden-import comtypes.gen.UIAutomationClient --collect-submodules comtypes.gen `
  --hidden-import pystray._win32 --collect-submodules anthropic `
  flow2.py
if ($LASTEXITCODE -ne 0) { throw "pyinstaller a échoué" }
Get-Item dist\Flow-2.0.exe | Select-Object Name, Length
