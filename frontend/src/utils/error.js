export function getApiError(e, fallback = '') {
  return e.response?.data?.detail || e.message || fallback
}
