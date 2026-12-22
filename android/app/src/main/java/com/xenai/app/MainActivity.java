package com.xenai.app;

import android.Manifest;
import android.app.DownloadManager;
import android.content.ContentValues;
import android.database.Cursor;
import android.os.Build;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.widget.Toast;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import org.json.JSONArray;
import org.json.JSONObject;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;

/**
 * App da Xenai: abre o site da Xenai numa tela cheia (WebView),
 * com login salvo, envio de fotos/arquivos e botão voltar.
 */
public class MainActivity extends Activity {

    private static final int PEDIDO_ARQUIVO = 1001;
    private static final int PEDIDO_MICROFONE = 1002;
    private PermissionRequest pedidoMicrofone;
    private WebView web;
    private ProgressBar carregando;
    private ValueCallback<Uri[]> callbackArquivo;
    private String host;
    private Intent compartilhamento;      // arquivos recebidos de outros apps esperando a página carregar
    private boolean paginaPronta = false;
    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        host = Uri.parse(BuildConfig.XENAI_URL).getHost();

        FrameLayout raiz = new FrameLayout(this);
        raiz.setBackgroundColor(Color.parseColor("#111111"));
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#111111"));
        raiz.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        carregando = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        carregando.setIndeterminate(true);
        carregando.getIndeterminateDrawable().setTint(Color.parseColor("#FACC15"));
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 12);
        raiz.addView(carregando, lp);
        setContentView(raiz);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setMediaPlaybackRequiresUserGesture(false);  // a voz da Xenai toca sozinha no CallHere
        s.setUserAgentString(s.getUserAgentString() + " XenaiApp/1.0");
        CookieManager.getInstance().setAcceptCookie(true);
        web.addJavascriptInterface(new Ponte(), "XenaiNativo");

        // downloads (arquivos da Xenai, .zip dos sites, vídeos): usa o gerenciador de downloads do Android
        web.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            if (!url.startsWith("http")) return;
            try {
                String nome = URLUtil.guessFileName(url, contentDisposition, mimeType);
                DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url));
                r.addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url));
                r.addRequestHeader("User-Agent", userAgent);
                r.setTitle(nome);
                r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, nome);
                ((DownloadManager) getSystemService(DOWNLOAD_SERVICE)).enqueue(r);
                Toast.makeText(this, "Baixando " + nome, Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(this, "Não consegui baixar o arquivo.", Toast.LENGTH_LONG).show();
            }
        });

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                // páginas da Xenai abrem no app; links externos abrem no navegador
                if (host != null && host.equals(u.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (ActivityNotFoundException ignored) { }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                carregando.setVisibility(View.GONE);
                CookieManager.getInstance().flush();
                Uri u = Uri.parse(url);
                paginaPronta = host != null && host.equals(u.getHost()) && !u.getPath().startsWith("/login");
                if (paginaPronta && compartilhamento != null) ui.postDelayed(() -> entregarCompartilhamento(), 900);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) mostrarErro();
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            // CallHere: o site pede microfone e/ou câmera -> pedimos a permissão do Android e liberamos
            @Override
            public void onPermissionRequest(final PermissionRequest req) {
                if (req.getOrigin() == null || !host.equals(req.getOrigin().getHost())) { req.deny(); return; }
                java.util.ArrayList<String> faltam = new java.util.ArrayList<>();
                for (String r : req.getResources()) {
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)
                            && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
                        faltam.add(Manifest.permission.RECORD_AUDIO);
                    if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r)
                            && checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED)
                        faltam.add(Manifest.permission.CAMERA);
                }
                if (faltam.isEmpty()) { liberar(req); return; }
                pedidoMicrofone = req;
                requestPermissions(faltam.toArray(new String[0]), PEDIDO_MICROFONE);
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (callbackArquivo != null) callbackArquivo.onReceiveValue(null);
                callbackArquivo = cb;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(Intent.createChooser(i, "Enviar para a Xenai"), PEDIDO_ARQUIVO);
                } catch (ActivityNotFoundException e) {
                    callbackArquivo = null;
                    return false;
                }
                return true;
            }
        });

        if (savedInstanceState != null) web.restoreState(savedInstanceState);
        else web.loadUrl(BuildConfig.XENAI_URL);
        receberIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        receberIntent(intent);
    }

    private void receberIntent(Intent i) {
        if (i == null) return;
        String a = i.getAction();
        if (!Intent.ACTION_SEND.equals(a) && !Intent.ACTION_SEND_MULTIPLE.equals(a)) return;
        compartilhamento = i;
        setIntent(new Intent(Intent.ACTION_MAIN));
        if (paginaPronta) entregarCompartilhamento();
    }

    private String nomeDe(Uri uri) {
        try (Cursor c = getContentResolver().query(uri, null, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int k = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (k >= 0) return c.getString(k);
            }
        } catch (Exception ignored) { }
        String s = uri.getLastPathSegment();
        return s != null ? s : "arquivo";
    }

    /** Lê os arquivos compartilhados e entrega para a página em pedaços (só para a página principal). */
    private void entregarCompartilhamento() {
        final Intent i = compartilhamento;
        compartilhamento = null;
        if (i == null) return;
        final ArrayList<Uri> uris = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(i.getAction())) {
            ArrayList<Uri> l = i.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
            if (l != null) uris.addAll(l);
        } else {
            Uri u = i.getParcelableExtra(Intent.EXTRA_STREAM);
            if (u != null) uris.add(u);
        }
        final String texto = i.getStringExtra(Intent.EXTRA_TEXT);
        new Thread(() -> {
            try {
                JSONArray itens = new JSONArray();
                for (int k = 0; k < uris.size() && k < 8; k++) {
                    JSONObject o = new JSONObject();
                    o.put("i", k);
                    o.put("nome", nomeDe(uris.get(k)));
                    String tipo = getContentResolver().getType(uris.get(k));
                    o.put("tipo", tipo != null ? tipo : "application/octet-stream");
                    itens.put(o);
                }
                JSONObject ini = new JSONObject();
                ini.put("itens", itens);
                ini.put("texto", texto != null ? texto : "");
                js("window.xenaiShareInicio && xenaiShareInicio(" + ini + ")");
                byte[] buf = new byte[384 * 1024];
                for (int k = 0; k < itens.length(); k++) {
                    try (InputStream in = getContentResolver().openInputStream(uris.get(k))) {
                        long total = 0;
                        int n;
                        while (in != null && (n = lerTudo(in, buf)) > 0) {
                            total += n;
                            if (total > 80L * 1024 * 1024) break;
                            String b64 = Base64.encodeToString(buf, 0, n, Base64.NO_WRAP);
                            js("xenaiSharePedaco(" + k + ",'" + b64 + "')");
                        }
                    }
                }
                js("xenaiShareFim()");
            } catch (Exception e) {
                ui.post(() -> Toast.makeText(this, "Não consegui abrir o arquivo compartilhado.", Toast.LENGTH_LONG).show());
            }
        }).start();
    }

    private static int lerTudo(InputStream in, byte[] buf) throws java.io.IOException {
        int total = 0, n;
        while (total < buf.length && (n = in.read(buf, total, buf.length - total)) > 0) total += n;
        return total;
    }

    private void js(final String codigo) {
        final Object trava = new Object();
        final boolean[] feito = {false};
        ui.post(() -> web.evaluateJavascript(codigo, v -> {
            synchronized (trava) { feito[0] = true; trava.notify(); }
        }));
        synchronized (trava) {
            long fim = System.currentTimeMillis() + 15000;
            while (!feito[0] && System.currentTimeMillis() < fim) {
                try { trava.wait(500); } catch (InterruptedException e) { return; }
            }
        }
    }

    /** Ponte usada pela página: salvar arquivos criados pela Xenai (código) na pasta Downloads. */
    private class Ponte {
        @JavascriptInterface
        public boolean salvarArquivo(String nome, String base64) {
            try {
                nome = new File(nome).getName().replaceAll("[^\\w.\\-]", "_");
                if (nome.isEmpty() || nome.length() > 80) nome = "arquivo.txt";
                byte[] dados = Base64.decode(base64, Base64.DEFAULT);
                if (dados.length > 20 * 1024 * 1024) return false;
                if (Build.VERSION.SDK_INT >= 29) {
                    ContentValues v = new ContentValues();
                    v.put(MediaStore.Downloads.DISPLAY_NAME, nome);
                    v.put(MediaStore.Downloads.MIME_TYPE, "application/octet-stream");
                    Uri u = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                    try (OutputStream o = getContentResolver().openOutputStream(u)) { o.write(dados); }
                } else {
                    File pasta = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                    try (OutputStream o = new FileOutputStream(new File(pasta, nome))) { o.write(dados); }
                }
                final String n = nome;
                ui.post(() -> Toast.makeText(MainActivity.this, n + " salvo em Downloads", Toast.LENGTH_SHORT).show());
                return true;
            } catch (Exception e) {
                return false;
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code != PEDIDO_MICROFONE || pedidoMicrofone == null) return;
        liberar(pedidoMicrofone);
        pedidoMicrofone = null;
    }

    /** Libera para o site só o que o Android permitiu (microfone, câmera). */
    private void liberar(PermissionRequest req) {
        java.util.ArrayList<String> ok = new java.util.ArrayList<>();
        for (String r : req.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)
                    && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) ok.add(r);
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(r)
                    && checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) ok.add(r);
        }
        if (ok.isEmpty()) req.deny(); else req.grant(ok.toArray(new String[0]));
    }

    private void mostrarErro() {
        String html = "<html><body style='background:#111;color:#eee;font-family:sans-serif;display:flex;"
                + "flex-direction:column;align-items:center;justify-content:center;height:100vh;margin:0;text-align:center'>"
                + "<div style='font-size:22px;font-weight:700;margin-bottom:8px'>Sem conexão com a Xenai</div>"
                + "<div style='color:#999;margin-bottom:24px;padding:0 24px'>Verifique sua internet ou tente de novo em instantes.</div>"
                + "<a href='" + BuildConfig.XENAI_URL + "' style='background:#FACC15;color:#1a1300;padding:12px 28px;"
                + "border-radius:12px;text-decoration:none;font-weight:700'>Tentar novamente</a></body></html>";
        web.loadDataWithBaseURL(BuildConfig.XENAI_URL, html, "text/html", "utf-8", null);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == PEDIDO_ARQUIVO && callbackArquivo != null) {
            Uri[] resultado = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    resultado = new Uri[n];
                    for (int k = 0; k < n; k++) resultado[k] = data.getClipData().getItemAt(k).getUri();
                } else if (data.getData() != null) {
                    resultado = new Uri[]{data.getData()};
                }
            }
            callbackArquivo.onReceiveValue(resultado);
            callbackArquivo = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
