package com.bridge.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

public final class MainActivity extends Activity {
    private static final String PREFERENCES = "bridge_mobile";
    private static final String SERVER_URL_KEY = "server_url";
    private static final int FILE_CHOOSER_REQUEST = 41;
    private static final int NAVY = Color.rgb(16, 35, 63);
    private static final int BLUE = Color.rgb(47, 103, 216);
    private static final int MUTED = Color.rgb(102, 112, 133);

    private WebView webView;
    private ProgressBar progressBar;
    private ValueCallback<Uri[]> fileChooserCallback;
    private Uri serverUri;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(NAVY);
        getWindow().setNavigationBarColor(NAVY);

        String savedUrl = getPreferences(MODE_PRIVATE)
                .getString(SERVER_URL_KEY, BuildConfig.BRIDGE_BASE_URL);
        Uri validatedUrl = validateServerUrl(savedUrl);
        if (validatedUrl == null) {
            showServerSetup(savedUrl);
        } else {
            openBridge(validatedUrl);
        }
    }

    private void showServerSetup(String initialValue) {
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
            webView = null;
        }
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setGravity(Gravity.CENTER_HORIZONTAL);
        layout.setPadding(dp(28), dp(36), dp(28), dp(28));
        layout.setBackgroundColor(Color.rgb(244, 247, 251));

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.bridge_logo);
        LinearLayout.LayoutParams logoParams = new LinearLayout.LayoutParams(dp(80), dp(80));
        logoParams.bottomMargin = dp(16);
        layout.addView(logo, logoParams);

        TextView title = new TextView(this);
        title.setText("Connect to Bridge");
        title.setTextColor(NAVY);
        title.setTextSize(25);
        title.setGravity(Gravity.CENTER);
        layout.addView(title, matchWidth());

        TextView instructions = new TextView(this);
        instructions.setText("Enter the HTTPS address where your Bridge website is hosted.");
        instructions.setTextColor(MUTED);
        instructions.setTextSize(15);
        instructions.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams instructionsParams = matchWidth();
        instructionsParams.topMargin = dp(8);
        instructionsParams.bottomMargin = dp(22);
        layout.addView(instructions, instructionsParams);

        EditText urlInput = new EditText(this);
        urlInput.setSingleLine(true);
        urlInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        urlInput.setHint("https://bridge.example.com");
        urlInput.setText(initialValue == null ? "" : initialValue);
        urlInput.setPadding(dp(14), dp(12), dp(14), dp(12));
        urlInput.setBackground(new ColorDrawable(Color.WHITE));
        layout.addView(urlInput, matchWidth());

        TextView note = new TextView(this);
        note.setText("Use your deployed public HTTPS URL, not localhost.");
        note.setTextColor(MUTED);
        note.setTextSize(13);
        LinearLayout.LayoutParams noteParams = matchWidth();
        noteParams.topMargin = dp(10);
        noteParams.bottomMargin = dp(20);
        layout.addView(note, noteParams);

        Button connect = new Button(this);
        connect.setText("Connect");
        connect.setTextColor(Color.WHITE);
        connect.setBackgroundTintList(android.content.res.ColorStateList.valueOf(BLUE));
        layout.addView(connect, matchWidth());
        connect.setOnClickListener(view -> {
            Uri url = validateServerUrl(urlInput.getText().toString());
            if (url == null) {
                urlInput.setError("Enter a valid website root using HTTPS.");
                return;
            }
            getPreferences(MODE_PRIVATE).edit()
                    .putString(SERVER_URL_KEY, url.toString())
                    .apply();
            openBridge(url);
        });

        setContentView(layout);
    }

    private void openBridge(Uri baseUri) {
        serverUri = baseUri;
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.WHITE);

        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(dp(12), 0, dp(8), 0);
        toolbar.setBackgroundColor(NAVY);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.bridge_logo);
        toolbar.addView(logo, new LinearLayout.LayoutParams(dp(36), dp(36)));

        TextView brand = new TextView(this);
        brand.setText("Bridge");
        brand.setTextColor(Color.WHITE);
        brand.setTextSize(18);
        brand.setPadding(dp(10), 0, 0, 0);
        LinearLayout.LayoutParams brandParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1);
        toolbar.addView(brand, brandParams);

        Button changeServer = new Button(this);
        changeServer.setText("Server");
        changeServer.setTextSize(12);
        changeServer.setOnClickListener(view -> showServerSetup(serverUri.toString()));
        toolbar.addView(changeServer, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        Button reload = new Button(this);
        reload.setText("Reload");
        reload.setTextSize(12);
        reload.setOnClickListener(view -> {
            if (webView != null) {
                webView.reload();
            }
        });
        toolbar.addView(reload, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(toolbar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(56)));

        FrameLayout page = new FrameLayout(this);
        webView = new WebView(this);
        webView.setBackgroundColor(Color.WHITE);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportMultipleWindows(false);
        webView.setWebViewClient(new BridgeWebViewClient());
        webView.setWebChromeClient(new BridgeChromeClient());
        page.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setMax(100);
        progressBar.setProgressTintList(android.content.res.ColorStateList.valueOf(BLUE));
        FrameLayout.LayoutParams progressParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(3), Gravity.TOP);
        page.addView(progressBar, progressParams);
        root.addView(page, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));

        setContentView(root);
        webView.loadUrl(baseUri.toString());
    }

    private Uri validateServerUrl(String value) {
        if (value == null || value.trim().isEmpty()) {
            return null;
        }
        try {
            Uri uri = Uri.parse(value.trim());
            if (!"https".equalsIgnoreCase(uri.getScheme())
                    || uri.getHost() == null
                    || uri.getUserInfo() != null
                    || uri.getQuery() != null
                    || uri.getFragment() != null
                    || (uri.getPath() != null && !uri.getPath().isEmpty()
                    && !"/".equals(uri.getPath()))) {
                return null;
            }
            return uri;
        } catch (IllegalArgumentException exception) {
            return null;
        }
    }

    private boolean isSameOrigin(Uri uri) {
        int basePort = serverUri == null ? -1 : serverUri.getPort();
        int targetPort = uri.getPort();
        if (basePort == -1) {
            basePort = 443;
        }
        if (targetPort == -1) {
            targetPort = 443;
        }
        return serverUri != null
                && serverUri.getScheme().equalsIgnoreCase(uri.getScheme())
                && serverUri.getHost().equalsIgnoreCase(uri.getHost())
                && basePort == targetPort;
    }

    private LinearLayout.LayoutParams matchWidth() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != FILE_CHOOSER_REQUEST || fileChooserCallback == null) {
            return;
        }
        Uri[] results = resultCode == RESULT_OK && data != null && data.getData() != null
                ? new Uri[]{data.getData()}
                : null;
        fileChooserCallback.onReceiveValue(results);
        fileChooserCallback = null;
    }

    @Override
    protected void onDestroy() {
        if (fileChooserCallback != null) {
            fileChooserCallback.onReceiveValue(null);
            fileChooserCallback = null;
        }
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        super.onBackPressed();
    }

    private final class BridgeWebViewClient extends WebViewClient {
        @Override
        public void onReceivedError(
                WebView view,
                WebResourceRequest request,
                WebResourceError error) {
            if (request.isForMainFrame()) {
                progressBar.setVisibility(View.GONE);
                Toast.makeText(MainActivity.this,
                        "Could not load Bridge. Check your connection and server URL.",
                        Toast.LENGTH_LONG).show();
            }
        }

        @Override
        public void onReceivedSslError(
                WebView view,
                android.webkit.SslErrorHandler handler,
                SslError error) {
            handler.cancel();
            Toast.makeText(MainActivity.this, "The website's security certificate is invalid.",
                    Toast.LENGTH_LONG).show();
        }

        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            Uri target = request.getUrl();
            if (isSameOrigin(target)) {
                return false;
            }
            if ("https".equalsIgnoreCase(target.getScheme())) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, target));
                } catch (ActivityNotFoundException exception) {
                    Toast.makeText(MainActivity.this, "No browser can open this link.",
                            Toast.LENGTH_SHORT).show();
                }
            }
            return true;
        }
    }

    private final class BridgeChromeClient extends WebChromeClient {
        @Override
        public void onProgressChanged(WebView view, int newProgress) {
            progressBar.setProgress(newProgress);
            progressBar.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
        }

        @Override
        public boolean onShowFileChooser(
                WebView view,
                ValueCallback<Uri[]> callback,
                FileChooserParams params) {
            if (fileChooserCallback != null) {
                fileChooserCallback.onReceiveValue(null);
            }
            fileChooserCallback = callback;
            Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            picker.addCategory(Intent.CATEGORY_OPENABLE);
            picker.setType("*/*");
            picker.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                    "application/pdf",
                    "text/plain",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            });
            try {
                startActivityForResult(picker, FILE_CHOOSER_REQUEST);
                return true;
            } catch (ActivityNotFoundException exception) {
                fileChooserCallback = null;
                callback.onReceiveValue(null);
                Toast.makeText(MainActivity.this, "No document picker is available.",
                        Toast.LENGTH_SHORT).show();
                return false;
            }
        }
    }
}
