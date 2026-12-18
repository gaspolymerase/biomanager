package org.biomanager.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import javax.net.ssl.SSLException;

/**
 * Asks for the lab server's address and checks it is a BioManager server before saving it.
 * As Change server (Back returns to the server it has), it asks first before leaving
 * changes made offline behind. Or, with no server, a lab on this phone (Start a lab on
 * this phone, or Open this phone's lab once there is one).
 */
public class SetupActivity extends Activity {
    private final ExecutorService background = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());

    private EditText field;
    private TextView message;
    private Button connect;
    private Button useLocal;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_setup);
        field = findViewById(R.id.server);
        message = findViewById(R.id.message);
        connect = findViewById(R.id.connect);
        useLocal = findViewById(R.id.local);
        useLocal.setText(OfflineStore.get(this).hasLocalLab() ? R.string.setup_local_open : R.string.setup_local);
        useLocal.setOnClickListener(v -> useLocal());

        String saved = Server.get(this);
        if (saved != null) field.setText(saved);
        field.requestFocus();

        connect.setOnClickListener(v -> check());
        field.setOnEditorActionListener((v, actionId, event) -> {
            boolean enterKey = event != null && event.getKeyCode() == KeyEvent.KEYCODE_ENTER
                    && event.getAction() == KeyEvent.ACTION_DOWN;
            if (actionId == EditorInfo.IME_ACTION_GO || enterKey) {
                check();
                return true;
            }
            return false;
        });
    }

    private void check() {
        if (!connect.isEnabled()) return;  // already checking: Enter can arrive as a key and as an action
        String address = Server.normalise(field.getText().toString());
        if (address == null) {
            show(getString(R.string.err_empty));
            return;
        }
        message.setVisibility(View.GONE);
        connect.setEnabled(false);
        useLocal.setEnabled(false);
        connect.setText(R.string.setup_checking);

        background.execute(() -> {
            String problem = probe(address);
            // Changes still waiting go along when the new address is the same lab;
            // otherwise ask before leaving them behind.
            String saved = Server.get(this);
            OfflineStore store = OfflineStore.get(this);
            int waiting = problem == null && saved != null && !saved.equals(address) ? store.queue().length() : 0;
            boolean leaving = waiting > 0 && !store.follow(address);
            main.post(() -> {
                if (isFinishing() || isDestroyed()) return;   // Back while it checked
                connect.setEnabled(true);
                useLocal.setEnabled(true);
                connect.setText(R.string.setup_connect);
                if (problem != null) {
                    show(problem);
                } else if (leaving) {
                    askFirst(address, saved, waiting);
                } else {
                    use(address);
                }
            });
        });
    }

    private void askFirst(String address, String saved, int waiting) {
        new AlertDialog.Builder(this)
                .setTitle(getResources().getQuantityString(R.plurals.leaving_title, waiting, waiting))
                .setMessage(getString(R.string.leaving_body, Uri.parse(address).getAuthority(), Uri.parse(saved).getAuthority()))
                .setPositiveButton(R.string.change_server, (dialog, which) -> use(address))
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    private void use(String address) {
        Server.set(this, address);
        Server.setLocal(this, false);   // the phone's own lab stays, to come back to
        if (address.startsWith("http://")) {
            Toast.makeText(this, R.string.warn_http, Toast.LENGTH_LONG).show();
        }
        // A fresh task holding only the main screen: nothing (an earlier setup
        // screen, the old server's page) is left underneath for Back to reveal.
        startActivity(new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        finish();
    }

    /** A lab on this phone: no server, nothing sent anywhere. */
    private void useLocal() {
        Server.setLocal(this, true);
        startActivity(new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        finish();
    }

    /** Null when the address answers /healthz like BioManager does, otherwise why not. */
    private String probe(String address) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(address + "/healthz").openConnection();
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(8000);
            connection.setInstanceFollowRedirects(true);
            int status = connection.getResponseCode();
            String body = "";
            if (status == 200) {
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(connection.getInputStream(), StandardCharsets.UTF_8))) {
                    String line = reader.readLine();
                    body = line == null ? "" : line.trim();
                }
            }
            return "ok".equals(body) ? null : getString(R.string.err_not_biomanager);
        } catch (SSLException e) {
            return getString(R.string.err_certificate);
        } catch (Exception e) {
            return getString(R.string.err_unreachable, address);
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void show(String text) {
        message.setText(text);
        message.setVisibility(View.VISIBLE);
    }

    @Override
    protected void onDestroy() {
        background.shutdownNow();
        super.onDestroy();
    }
}
