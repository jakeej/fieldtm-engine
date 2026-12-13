$base = "https://fieldtm-engine.onrender.com"
Clear-Host
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   FIELDTM (REVISION TO REVENUE) - CEO COMMAND CENTER     " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " [1] Open Public Sales Page ($base)"
Write-Host " [2] Open 10-Second Interactive Browser Demo ($base/demo)"
Write-Host " [3] Open Master Contractor Portal + COR Bundle PDF"
Write-Host " [4] View Live Admin Revenue & Tenant Stats (/admin)"
Write-Host " [5] Mint Personalized Sonoma/Bay Area Permit Demos (permit_hunter.py)"
Write-Host " [6] Backup Full Cloud Database Locally (backup_cloud.ps1)"
Write-Host " [7] Wire Dedicated (707) Twilio Number After Upgrade (wire_707.ps1)"
Write-Host " [8] Run 8-Point Production Cloud Smoke Test (verify_deploy.py)"
Write-Host " [9] Open Printable Sales Sheet & Pilot Agreement PDFs"
Write-Host "==========================================================" -ForegroundColor Cyan
$choice = Read-Host "Select an action (1-9)"
switch ($choice) {
    "1" { Start-Process "$base/" }
    "2" { Start-Process "$base/demo" }
    "3" { Start-Process "$base/portal/master-707-portal"; Start-Process "$base/cor/master-707-portal.pdf" }
    "4" { Start-Process "$base/admin?key=fieldtm-admin-707" }
    "5" { python C:\FieldTM\permit_hunter.py; Invoke-Item C:\FieldTM\ready_to_send_demos.csv }
    "6" { powershell -ep bypass C:\FieldTM\backup_cloud.ps1 }
    "7" { powershell -ep bypass C:\FieldTM\wire_707.ps1 }
    "8" { python C:\FieldTM\verify_deploy.py }
    "9" { Invoke-Item C:\FieldTM\FieldTM_1Page_Contractor_Sheet.pdf; Invoke-Item C:\FieldTM\FieldTM_Pilot_Agreement.pdf }
}
