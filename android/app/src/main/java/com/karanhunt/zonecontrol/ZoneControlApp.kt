package com.karanhunt.zonecontrol

import android.app.Application
import com.karanhunt.zonecontrol.data.AppContainer

class ZoneControlApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }
}
