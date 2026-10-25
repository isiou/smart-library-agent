/** 键盘输入的小工具：输入法组合期间的 Enter 属于选字，不是提交。 */
export function isImeEnter(event) {
  return Boolean(event?.isComposing || event?.keyCode === 229)
}
