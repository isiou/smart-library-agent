/**
 * Single place that knows how to react to an expired/invalid session.
 *
 * Both the axios interceptor and the raw-fetch SSE path used to clear
 * localStorage directly and leave the Pinia auth store untouched, so the UI kept
 * showing the user as signed in, no login prompt appeared (`/login` redirects
 * straight back to `/chat`), and chat silently degraded to guest mode — the
 * answer streamed but nothing was saved. Everything now funnels through here so
 * the store, storage and route agree.
 */
export async function handleUnauthorized() {
  localStorage.removeItem('auth_token')
  localStorage.removeItem('auth_user')

  try {
    // Dynamic import avoids a cycle: the auth store imports this module's peers.
    const { useAuthStore } = await import('../stores/auth')
    useAuthStore().logout()
  } catch {
    // Store not ready (very early startup) — storage is cleared, which is enough.
  }

  try {
    const { default: router } = await import('../router')
    // `?login=1` is what actually opens the login modal; a bare `/login` is a
    // redirect back to /chat and showed the user nothing.
    if (router.currentRoute.value.path !== '/chat') {
      await router.push({ path: '/chat', query: { login: '1' } })
    } else {
      await router.replace({ path: '/chat', query: { login: '1' } })
    }
  } catch {
    // Router unavailable — the next navigation will still be unauthenticated.
  }
}

/** Read the bearer token used by non-axios (SSE) requests. */
export function currentToken() {
  return localStorage.getItem('auth_token')
}
