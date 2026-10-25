/**
 * 兴趣分析页按需注册的 ECharts 模块。
 *
 * 只注册实际用到的图表与组件：完整包会把地图、3D、关系图之外的渲染器一起打进
 * chunk。`CommunityView` 在用户真正点开兴趣分析时才动态导入本模块。
 */
import { BarChart, GraphChart, HeatmapChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  BarChart,
  GraphChart,
  HeatmapChart,
  LineChart,
  PieChart,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  VisualMapComponent,
  LabelLayout,
  CanvasRenderer,
])

export default echarts
