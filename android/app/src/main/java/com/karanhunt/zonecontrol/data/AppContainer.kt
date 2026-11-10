package com.karanhunt.zonecontrol.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import com.karanhunt.zonecontrol.BuildConfig
import io.github.jan.supabase.SupabaseClient
import io.github.jan.supabase.auth.Auth
import io.github.jan.supabase.auth.auth
import io.github.jan.supabase.auth.providers.builtin.Email
import io.github.jan.supabase.auth.status.SessionStatus
import io.github.jan.supabase.createSupabaseClient
import io.github.jan.supabase.postgrest.Postgrest
import io.github.jan.supabase.realtime.Realtime
import io.github.jan.supabase.serializer.KotlinXSerializer
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.serialization.json.Json

/** Manual dependency container (no DI framework — keep it simple). */
class AppContainer(private val context: Context) {

    /** HTTPS only, except debug builds may use http:// for a local `supabase start` stack. */
    val isConfigured: Boolean =
        (BuildConfig.SUPABASE_URL.startsWith("https://") ||
            (BuildConfig.DEBUG && BuildConfig.SUPABASE_URL.startsWith("http://"))) &&
            BuildConfig.SUPABASE_ANON_KEY.isNotBlank()

    /** Anon key + user login only. The service-role key never ships in the app (rule 9). */
    val supabase: SupabaseClient by lazy {
        createSupabaseClient(BuildConfig.SUPABASE_URL, BuildConfig.SUPABASE_ANON_KEY) {
            defaultSerializer = KotlinXSerializer(Json { ignoreUnknownKeys = true; isLenient = true })
            install(Auth)       // session is persisted on the device by default (T01)
            install(Postgrest)
            install(Realtime)
        }
    }

    val auth: AuthRepository by lazy { AuthRepository(supabase) }
    val rooms: RoomRepository by lazy { RoomRepository(supabase) }

    /** true while the phone has a network with internet (FR-A7 "No connection" banner). */
    val online: Flow<Boolean> = callbackFlow {
        val cm = context.getSystemService(ConnectivityManager::class.java)
        fun current(): Boolean = cm.getNetworkCapabilities(cm.activeNetwork)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { trySend(true) }
            override fun onLost(network: Network) { trySend(current()) }
        }
        trySend(current())
        cm.registerDefaultNetworkCallback(cb)
        awaitClose { cm.unregisterNetworkCallback(cb) }
    }.distinctUntilChanged()
}

class AuthRepository(private val supabase: SupabaseClient) {
    val status: StateFlow<SessionStatus> get() = supabase.auth.sessionStatus

    suspend fun signIn(email: String, password: String) {
        supabase.auth.signInWith(Email) {
            this.email = email
            this.password = password
        }
    }

    suspend fun signOut() = supabase.auth.signOut()

    fun currentUserEmail(): String? = supabase.auth.currentUserOrNull()?.email
    fun currentUserId(): String? = supabase.auth.currentUserOrNull()?.id
}
