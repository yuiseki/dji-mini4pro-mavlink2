package io.github.yuiseki.mini4probridge

import android.app.Application
import android.content.Context

/**
 * Nothing of DJI's SDK may be named in this class: Android makes it before [attachBaseContext] has unpacked the SDK's
 * classes, and the app would end there. What needs them is in [Sdk].
 */
class App : Application() {
    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        com.cySdkyc.clx.Helper.install(this)
    }

    override fun onCreate() {
        super.onCreate()
        MacLink.register(this)
        Sdk.start(this)
    }
}
