# Bridge Android app

This Android app wraps the existing Bridge website and keeps its login session in
Android WebView storage. It supports the website's document picker and permits
navigation inside the configured Bridge site; other HTTPS links open in the
device browser.

## Configure and build

### Deploy the backend to Render Free

The root `render.yaml` configures the FastAPI website and API as a Render Free
web service. To deploy it:

1. Commit and push the repository, including `render.yaml`, to the `main`
   branch on GitHub.
2. In Render, choose **New > Blueprint**, connect the GitHub repository, and
   apply the `bridge-platform` service configuration on the Free plan.
3. Wait for the first deploy to finish. Copy the service's public
   `https://...onrender.com` URL into the Bridge APK.

Render Free services spin down when idle and their local filesystem is
ephemeral. Because this app stores accounts, uploaded documents, and deal-room
messages in a local SQLite database, this free demo can lose that data after a
spin-down, restart, or redeploy. The first request after idle may also take
about a minute while the service starts. Use synthetic/demo data only.

### Build the Android APK

1. Use the deployed FastAPI app's public HTTPS URL.
2. Install JDK 17-21 and the Android command-line tools (Android Studio is not
   required). Download Google's **Command line tools only** package from
   [Android Studio downloads](https://developer.android.com/studio#command-line-tools-only).
   Extract it so `cmdline-tools\latest\bin\sdkmanager.bat` exists under your
   SDK folder (for example, `C:\Android\Sdk`).
3. In the VS Code PowerShell terminal, set the paths for that terminal session:

   ```powershell
   $env:JAVA_HOME = "C:\Path\To\JDK-17"
   $env:ANDROID_HOME = "C:\Android\Sdk"
   $env:Path = "$env:JAVA_HOME\bin;$env:ANDROID_HOME\cmdline-tools\latest\bin;$env:Path"
   ```

4. Accept the Android SDK licenses, then install the required packages:

   ```powershell
   sdkmanager.bat --sdk_root="$env:ANDROID_HOME" --licenses
   sdkmanager.bat --sdk_root="$env:ANDROID_HOME" "platform-tools" "platforms;android-35" "build-tools;35.0.0"
   ```

5. In VS Code, run **Terminal > Run Build Task > Build Bridge Android APK**,
   or run `.\android-app\build-apk.ps1` in its PowerShell terminal. The APK is
   written to `android-app\app\build\outputs\apk\debug\app-debug.apk`.
6. Install that APK and enter the deployed site root (for example,
   `https://bridge.example.com`) on the first screen.

The server URL can optionally be embedded at build time with the Gradle
property `bridgeBaseUrl`; otherwise the app asks for it on first launch. The
app requires HTTPS for the server URL. Do not use `localhost` as the URL on a
phone: it refers to the phone itself.

For distribution outside development/testing, configure a release signing key
securely before building a release APK. The debug APK is signed with a
development key and is intended for testing.
