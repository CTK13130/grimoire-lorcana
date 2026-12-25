package __PKG__;

import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Mise à jour de Grimoire Lorcana sans passer par le navigateur : l'appli télécharge la nouvelle
 * APK (publiée sur GitHub) puis ouvre l'installation d'Android. La collection est conservée,
 * car la nouvelle APK est signée avec la même clé. Seules les APK du dépôt officiel sont acceptées.
 */
@CapacitorPlugin(name = "MiseAJour")
public class MiseAJourPlugin extends Plugin {

    private static final String DEPOT = "https://github.com/CTK13130/grimoire-lorcana/releases/";
    private volatile boolean enCours = false;

    /** Peut-on installer tout de suite (autorisation « Installer des applis inconnues ») ? */
    @PluginMethod
    public void etat(PluginCall call) {
        JSObject r = new JSObject();
        r.put("autorise", autorise());
        r.put("enCours", enCours);
        call.resolve(r);
    }

    /** Télécharge l'APK (si pas déjà fait) puis lance l'installation ; progression : événement « progres ». */
    @PluginMethod
    public void installer(PluginCall call) {
        final String url = call.getString("url", "");
        if (url == null || !url.startsWith(DEPOT) || !url.endsWith(".apk")) {
            call.reject("adresse de mise à jour refusée", "ADRESSE");
            return;
        }
        if (enCours) {
            call.reject("téléchargement déjà en cours", "EN_COURS");
            return;
        }
        enCours = true;
        new Thread(() -> {
            try {
                File dir = new File(getContext().getCacheDir(), "maj");
                if (!dir.exists() && !dir.mkdirs()) throw new IOException("dossier de mise à jour impossible à créer");
                File apk = new File(dir, "Grimoire-Lorcana.apk");
                File src = new File(dir, "source.txt");
                boolean deja = apk.isFile() && apk.length() > 1_000_000 && src.isFile() && url.equals(lire(src));
                if (!deja) {
                    telecharger(url, apk);
                    ecrire(src, url);
                }
                JSObject r = new JSObject();
                if (!autorise()) {
                    // première fois : Android demande d'autoriser Grimoire à installer des applis
                    Intent s = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + getContext().getPackageName()));
                    s.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    getContext().startActivity(s);
                    r.put("etat", "autorisation");
                } else {
                    Uri u = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".fileprovider", apk);
                    Intent i = new Intent(Intent.ACTION_VIEW);
                    i.setDataAndType(u, "application/vnd.android.package-archive");
                    i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                    getContext().startActivity(i);
                    r.put("etat", "installation");
                }
                call.resolve(r);
            } catch (Exception e) {
                call.reject(e.getClass().getSimpleName() + " : " + e.getMessage(), "ECHEC");
            } finally {
                enCours = false;
            }
        }).start();
    }

    private boolean autorise() {
        return Build.VERSION.SDK_INT < 26 || getContext().getPackageManager().canRequestPackageInstalls();
    }

    private void telecharger(String adresse, File dest) throws IOException {
        File tmp = new File(dest.getPath() + ".part");
        HttpURLConnection c = (HttpURLConnection) new URL(adresse).openConnection();
        c.setInstanceFollowRedirects(true);
        c.setConnectTimeout(20000);
        c.setReadTimeout(30000);
        c.setRequestProperty("User-Agent", "GrimoireLorcana-maj");
        int code = c.getResponseCode();
        if (code != 200) throw new IOException("téléchargement refusé (HTTP " + code + ")");
        long total = c.getContentLengthLong();
        long recu = 0;
        int dernier = -1;
        try (InputStream in = c.getInputStream(); OutputStream out = new FileOutputStream(tmp)) {
            byte[] buf = new byte[1 << 16];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
                recu += n;
                int pct = total > 0 ? (int) (recu * 100 / total) : -1;
                if (pct != dernier) {
                    dernier = pct;
                    JSObject p = new JSObject();
                    p.put("pct", pct);
                    p.put("recu", recu);
                    p.put("total", total);
                    notifyListeners("progres", p);
                }
            }
        } finally {
            c.disconnect();
        }
        if (total > 0 && recu != total) throw new IOException("téléchargement incomplet");
        if (dest.exists() && !dest.delete()) throw new IOException("ancienne APK impossible à remplacer");
        if (!tmp.renameTo(dest)) throw new IOException("APK impossible à enregistrer");
    }

    private static String lire(File f) {
        try (InputStream in = new FileInputStream(f)) {
            byte[] b = new byte[(int) Math.min(f.length(), 4096)];
            int n = in.read(b);
            return n > 0 ? new String(b, 0, n, StandardCharsets.UTF_8).trim() : "";
        } catch (IOException e) {
            return "";
        }
    }

    private static void ecrire(File f, String s) throws IOException {
        try (OutputStream out = new FileOutputStream(f)) {
            out.write(s.getBytes(StandardCharsets.UTF_8));
        }
    }
}
