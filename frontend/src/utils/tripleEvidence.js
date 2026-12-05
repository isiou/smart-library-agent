/** 关系「原文依据」的取值 */
export function evidenceOf(relation) {
  return relation?.source_span || relation?.evidence || ''
}
