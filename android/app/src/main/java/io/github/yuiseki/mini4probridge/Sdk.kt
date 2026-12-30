package io.github.yuiseki.mini4probridge

import android.app.Application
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
object Sdk {
    private val main = Handler(Looper.getMainLooper())
    private val waiting = mutableMapOf<Any, () -> Unit>()
    private var ready = false
    private var initialized = false

    /**
     * Runs [what] on the main thread as soon as the SDK can be used, a few seconds after the app was opened: once it is
     * registered, initialized is too early. Who listens before gets no error, and never hears anything. The last wish of each [owner] counts.
     */
    fun whenReady(owner: Any, what: () -> Unit) {
        main.post { if (ready) what() else waiting[owner] = what }
    }

    fun forget(owner: Any) {
        main.post { waiting.remove(owner) }
    }

    private fun open() {
        main.post {
            if (ready) return@post
            ready = true
            waiting.values.toList().also { waiting.clear() }.forEach { it() }
        }
    }

    fun start(app: Application) {
        SDKManager.getInstance().init(app, InitSettings(SDKLinKMode.LOCAL), object : SDKManagerCallback {
            override fun onInitProcess(event: DJISDKInitEvent, totalProcess: Int) {
                LinkLog.i("sdk: $event")
                if (event == DJISDKInitEvent.INITIALIZE_COMPLETE) {
                    initialized = true
                    SDKManager.getInstance().registerApp()
                }
            }

            override fun onRegisterSuccess() {
                LinkLog.i("sdk: registered")
                open()
            }

            override fun onRegisterFailure(error: IDJIError) {
                LinkLog.w("sdk: not registered: $error")
                main.post { Toast.makeText(app, "DJI registration failed: ${error.errorCode()}", Toast.LENGTH_LONG).show() }
            }

            override fun onProductConnect(productId: Int) {
                LinkLog.i("sdk: product $productId connected")
                open()
            }
            override fun onProductDisconnect(productId: Int) = LinkLog.i("sdk: product $productId gone")
            override fun onProductChanged(productId: Int) = LinkLog.i("sdk: product $productId")
            override fun onRemoteServerStateUpdated(serverState: ServerState) = Unit // only for DJI's own controllers with a screen
            override fun onRemoteServerCompatibleError(error: IDJIError) = LinkLog.w("sdk: $error")

            @Deprecated("Deprecated in the SDK")
            override fun onDatabaseDownloadProgress(current: Long, total: Long) = Unit
        })
        // The first registration needs the internet, which may come later.
        DJINetworkManager.getInstance().addNetworkStatusListener { online ->
            if (initialized && online && !SDKManager.getInstance().isRegistered) SDKManager.getInstance().registerApp()
        }
    }
}
