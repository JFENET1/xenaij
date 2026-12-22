package com.xenai.app;

import android.Manifest;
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
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) mostrarErro();
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            // CallHere: o site pede o microfone -> pedimos a permissão do Android e liberamos
            @Override
            public void onPermissionRequest(final PermissionRequest req) {
                boolean querMic = false;
                for (String r : req.getResources()) {
                    if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)) querMic = true;
                }
                if (!querMic || req.getOrigin() == null || !host.equals(req.getOrigin().getHost())) {
                    req.deny();
                    return;
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    req.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
                } else {
                    pedidoMicrofone = req;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, PEDIDO_MICROFONE);
                }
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
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] perms, int[] results) {
        super.onRequestPermissionsResult(code, perms, results);
        if (code != PEDIDO_MICROFONE || pedidoMicrofone == null) return;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            pedidoMicrofone.grant(new String[]{PermissionRequest.RESOURCE_AUDIO_CAPTURE});
        } else {
            pedidoMicrofone.deny();
        }
        pedidoMicrofone = null;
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
