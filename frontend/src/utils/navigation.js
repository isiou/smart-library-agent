/** 路由滚动策略：同页只改查询串时保持视口。 */
export function isQueryOnlyChange(to, from) {
  return Boolean(from?.path) && to.path === from.path && !to.hash
}
