/** Mermaid 懒加载与主题适配：只在回答包含流程图时加载 */

let mermaidPromise = null
let renderSeq = 0

/** 读取当前设计令牌，供 Mermaid 的 SVG 与站点明暗主题保持一致 */
function readThemeVariables() {
  if (typeof window === 'undefined') return {}
  const style = getComputedStyle(document.documentElement)
  const token = (name, fallback) => style.getPropertyValue(name).trim() || fallback
  return {
    fontFamily: token('--font-sans', 'Inter, system-ui, sans-serif'),
    fontSize: '13px',
    primaryColor: token('--color-bg-subtle', '#f6f7f8'),
    primaryTextColor: token('--color-text', '#1f2328'),
    primaryBorderColor: token('--color-border-input', '#7c8ba1'),
    secondaryColor: token('--color-primary-light', '#eef3fe'),
    secondaryTextColor: token('--color-text-secondary', '#4b5563'),
    secondaryBorderColor: token('--color-border', '#ebedf0'),
    tertiaryColor: token('--color-surface', '#ffffff'),
    tertiaryTextColor: token('--color-text', '#1f2328'),
    tertiaryBorderColor: token('--color-border', '#ebedf0'),
    lineColor: token('--color-border-input', '#7c8ba1'),
    textColor: token('--color-text', '#1f2328'),
    edgeLabelBackground: token('--color-surface', '#ffffff'),
    clusterBkg: token('--color-bg-subtle', '#f6f7f8'),
    clusterBorder: token('--color-border', '#ebedf0'),
    noteBkgColor: token('--color-warning-bg', '#fef3c7'),
    noteTextColor: token('--color-warning-text', '#b45309'),
    noteBorderColor: token('--color-warning', '#d97706'),
  }
}

/** 加载Mermaid信息 */
async function loadMermaid() {
  if (!mermaidPromise) mermaidPromise = import('mermaid').then((module) => module.default)
  return mermaidPromise
}

/** 渲染一段 Mermaid 代码为 SVG；调用方负责在 onMounted 后执行
 * @param code 参数值
 */
export async function renderMermaidSvg(code) {
  if (!code || typeof document === 'undefined') return ''
  const mermaid = await loadMermaid()
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: 'strict',
    theme: 'base',
    themeVariables: readThemeVariables(),
    maxTextSize: 20000,
    maxEdges: 40,
    flowchart: {
      htmlLabels: false,
      curve: 'basis',
      nodeSpacing: 28,
      rankSpacing: 36,
      padding: 8,
      wrappingWidth: 240,
    },
  })
  const id = `mermaid-diagram-${Date.now()}-${++renderSeq}`
  const result = await mermaid.render(id, code)
  return result.svg || ''
}
