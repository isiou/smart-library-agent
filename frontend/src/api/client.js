import axios from 'axios'
import config from '../config'
import { handleUnauthorized } from './session'

const client = axios.create({
  baseURL: config.apiBaseUrl,
  timeout: config.timeout,
  headers: { 'Content-Type': 'application/json' },
})

client.interceptors.request.use((reqConfig) => {
  const token = localStorage.getItem('auth_token')
  if (token) {
    reqConfig.headers.Authorization = `Bearer ${token}`
  }
  return reqConfig
})

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { config: reqConfig } = error
    if (error.response?.status === 401) {
      // Clears storage AND resyncs the auth store + opens the login prompt.
      // Doing only the former left the UI looking signed in while every request
      // silently failed.
      await handleUnauthorized()
    } else if (reqConfig) {
      const status = error.response?.status
      const isNetworkOrServerError = !error.response || status >= 500 || status === 429
      const method = reqConfig.method?.toLowerCase()
      const isIdempotent = ['get', 'head', 'options', 'put', 'delete'].includes(method)

      if (isNetworkOrServerError && isIdempotent) {
        reqConfig._retryCount = reqConfig._retryCount || 0
        if (reqConfig._retryCount < config.retryCount) {
          reqConfig._retryCount += 1
          console.warn(`Request failed, retrying (${reqConfig._retryCount}/${config.retryCount})...`)
          await new Promise((resolve) => setTimeout(resolve, config.retryDelay))
          return client(reqConfig)
        }
      }
    }
    console.error('API Error:', error.response?.data || error.message)
    return Promise.reject(error)
  },
)

export default client
