package io.github.yuiseki.mini4probridge

import android.app.Application
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import dji.open.pilot.client.manager.ServerState
import dji.v5.common.error.IDJIError
import dji.v5.common.register.DJISDKInitEvent
import dji.v5.common.register.InitSettings
import dji.v5.common.register.SDKLinKMode
import dji.v5.manager.SDKManager
import dji.v5.manager.interfaces.SDKManagerCallback
import dji.v5.network.DJINetworkManager

/** Starts DJI's SDK and registers the app with its key. Without that the SDK never shows an aircraft. */
class App : Application() {
    private var ready = false

    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        // Unpacks the SDK's classes. Nothing of the SDK may be touched before.
        com.cySdkyc.clx.Helper.install(this)
    }

    override fun onCreate() {
        super.onCreate()
        MacLink.register(this)
        SDKManager.getInstance().init(this, InitSettings(SDKLinKMode.LOCAL), object : SDKManagerCallback {
            override fun onInitProcess(event: DJISDKInitEvent, totalProcess: Int) {
                LinkLog.i("sdk: $event")
                if (event == DJISDKInitEvent.INITIALIZE_COMPLETE) {
                    ready = true
                    SDKManager.getInstance().registerApp()
                }
            }

            override fun onRegisterSuccess() = LinkLog.i("sdk: registered")

            override fun onRegisterFailure(error: IDJIError) {
                LinkLog.w("sdk: not registered: $error")
                Handler(Looper.getMainLooper()).post { Toast.makeText(this@App, "DJI の登録に失敗: ${error.errorCode()}", Toast.LENGTH_LONG).show() }
            }

            override fun onProductConnect(productId: Int) = LinkLog.i("sdk: product $productId connected")
            override fun onProductDisconnect(productId: Int) = LinkLog.i("sdk: product $productId gone")
            override fun onProductChanged(productId: Int) = LinkLog.i("sdk: product $productId")
            override fun onRemoteServerStateUpdated(serverState: ServerState) = Unit // only for DJI's own controllers with a screen
            override fun onRemoteServerCompatibleError(error: IDJIError) = LinkLog.w("sdk: $error")

            @Deprecated("Deprecated in the SDK")
            override fun onDatabaseDownloadProgress(current: Long, total: Long) = Unit
        })
        // The first registration needs the internet, which may come later.
        DJINetworkManager.getInstance().addNetworkStatusListener { online ->
            if (ready && online && !SDKManager.getInstance().isRegistered) SDKManager.getInstance().registerApp()
        }
    }
}
