package __PKG__;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Intent;
import android.content.UriPermission;
import android.database.Cursor;
import android.net.Uri;
import android.provider.OpenableColumns;
import androidx.activity.result.ActivityResult;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/**
 * Sauvegarde automatique de Grimoire Lorcana dans un fichier choisi par l'utilisateur
 * (Google Drive ou un dossier du téléphone) grâce au sélecteur de fichiers d'Android.
 * L'appli ne reçoit l'accès qu'à ce seul fichier.
 */
@CapacitorPlugin(name = "Sauvegarde")
public class SauvegardePlugin extends Plugin {

    private static final int RW = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;

    /** « Enregistrer sous… » : l'utilisateur choisit le dossier (Drive…) et le nom du fichier. */
    @PluginMethod
    public void creer(PluginCall call) {
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("application/json");
        i.putExtra(Intent.EXTRA_TITLE, call.getString("nom", "Grimoire-sauvegarde.json"));
        i.addFlags(RW | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(call, i, "apresChoix");
    }

    /** Ouvrir une sauvegarde existante (nouveau téléphone, restauration). */
    @PluginMethod
    public void ouvrir(PluginCall call) {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        i.addFlags(RW | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(call, i, "apresChoix");
    }

    @ActivityCallback
    private void apresChoix(PluginCall call, ActivityResult res) {
        if (call == null) return;
        Intent data = res.getData();
        if (res.getResultCode() != Activity.RESULT_OK || data == null || data.getData() == null) {
            call.reject("annule", "ANNULE");
            return;
        }
        Uri u = data.getData();
        ContentResolver cr = getContext().getContentResolver();
        boolean ecriture = true;
        try {
            cr.takePersistableUriPermission(u, RW);
        } catch (Exception e) {
            ecriture = false;
            try {
                cr.takePersistableUriPermission(u, Intent.FLAG_GRANT_READ_URI_PERMISSION);
            } catch (Exception ignore) {}
        }
        JSObject r = new JSObject();
        r.put("uri", u.toString());
        r.put("nom", nomDe(u));
        r.put("ecriture", ecriture);
        call.resolve(r);
    }

    /** Écrit le texte dans le fichier (remplace le contenu). */
    @PluginMethod
    public void ecrire(final PluginCall call) {
        final String s = call.getString("uri");
        final String t = call.getString("texte", "");
        if (s == null) {
            call.reject("emplacement manquant");
            return;
        }
        new Thread(() -> {
            Uri u = Uri.parse(s);
            byte[] b = t.getBytes(StandardCharsets.UTF_8);
            String err = "?";
            for (String mode : new String[] { "wt", "w", "rwt" }) {
                try (OutputStream o = getContext().getContentResolver().openOutputStream(u, mode)) {
                    if (o == null) throw new IOException("flux indisponible");
                    o.write(b);
                    o.flush();
                    JSObject r = new JSObject();
                    r.put("mode", mode);
                    r.put("octets", b.length);
                    call.resolve(r);
                    return;
                } catch (SecurityException e) {
                    call.reject("acces refuse", "ACCES", e);
                    return;
                } catch (Exception e) {
                    err = e.getClass().getSimpleName() + " : " + e.getMessage();
                }
            }
            call.reject("ecriture impossible (" + err + ")", "ECRITURE");
        }).start();
    }

    /** Lit le fichier choisi. */
    @PluginMethod
    public void lire(final PluginCall call) {
        final String s = call.getString("uri");
        if (s == null) {
            call.reject("emplacement manquant");
            return;
        }
        new Thread(() -> {
            try (InputStream in = getContext().getContentResolver().openInputStream(Uri.parse(s))) {
                if (in == null) throw new IOException("flux indisponible");
                ByteArrayOutputStream bo = new ByteArrayOutputStream();
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) bo.write(buf, 0, n);
                JSObject r = new JSObject();
                r.put("texte", new String(bo.toByteArray(), StandardCharsets.UTF_8));
                call.resolve(r);
            } catch (SecurityException e) {
                call.reject("acces refuse", "ACCES", e);
            } catch (Exception e) {
                call.reject("lecture impossible (" + e.getMessage() + ")", "LECTURE");
            }
        }).start();
    }

    /** L'appli a-t-elle toujours le droit d'écrire dans ce fichier ? */
    @PluginMethod
    public void etat(PluginCall call) {
        String s = call.getString("uri");
        boolean lecture = false, ecriture = false;
        if (s != null) {
            for (UriPermission p : getContext().getContentResolver().getPersistedUriPermissions()) {
                if (p.getUri().toString().equals(s)) {
                    lecture = p.isReadPermission();
                    ecriture = p.isWritePermission();
                }
            }
        }
        JSObject r = new JSObject();
        r.put("lecture", lecture);
        r.put("ecriture", ecriture);
        r.put("nom", s != null && lecture ? nomDe(Uri.parse(s)) : null);
        call.resolve(r);
    }

    /** Oublie l'emplacement (l'appli n'aura plus accès au fichier). */
    @PluginMethod
    public void oublier(PluginCall call) {
        String s = call.getString("uri");
        if (s != null) {
            try {
                getContext().getContentResolver().releasePersistableUriPermission(Uri.parse(s), RW);
            } catch (Exception ignore) {}
        }
        call.resolve();
    }

    private String nomDe(Uri u) {
        try (Cursor c = getContext().getContentResolver().query(u, new String[] { OpenableColumns.DISPLAY_NAME }, null, null, null)) {
            if (c != null && c.moveToFirst()) return c.getString(0);
        } catch (Exception ignore) {}
        return null;
    }
}
