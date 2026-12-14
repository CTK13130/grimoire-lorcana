"""Correctif de @capacitor/background-runner (Android) : toucher une notification de prix
ouvre la carte sur Cardmarket.

Dans la version 2.x du module, toucher une notification envoyée par la tâche de fond ne fait
rien sur Android (intention « .NOTIFICATION_CLICKED » qu'aucune activité ne reçoit). On la
remplace : si la tâche de fond a passé une adresse https dans « actionTypeId », le toucher
ouvre cette adresse ; sinon il ouvre l'appli.
"""
import pathlib, re, sys

p = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                 "node_modules/@capacitor/background-runner/android/src/main/java/io/ionic/backgroundrunner/plugin/api/Notifications.kt")
if not p.exists():
    print(f"::warning::{p} introuvable : correctif des notifications non appliqué"); sys.exit(0)
s = p.read_text(encoding="utf-8")
if "GRIMOIRE_OPEN_URL" in s:
    print("correctif déjà appliqué"); sys.exit(0)
pat = re.compile(r'val actionIntent = Intent\("\.NOTIFICATION_CLICKED"\)\.apply \{.*?\n\s*\}\n', re.S)
new = '''val openUrl = it.actionTypeId // GRIMOIRE_OPEN_URL
            val actionIntent = if (openUrl != null && openUrl.startsWith("https://")) {
                Intent(Intent.ACTION_VIEW, Uri.parse(openUrl)).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
            } else {
                (context.packageManager.getLaunchIntentForPackage(context.packageName) ?: Intent()).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
            }
'''
s2, n = pat.subn(new, s, count=1)
if n != 1:
    print("::warning::bloc des notifications non trouvé : correctif non appliqué"); sys.exit(0)
if "import android.net.Uri" not in s2:
    s2 = s2.replace("import android.content.Intent\n", "import android.content.Intent\nimport android.net.Uri\n", 1)
p.write_text(s2, encoding="utf-8")
print("correctif des notifications appliqué")
