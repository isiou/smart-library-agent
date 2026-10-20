/**
 * 关系「原文依据」的取值。
 *
 * 同一个数据库列 `knowledge_triples.source_span` 在两个端点里用了两个名字：
 * `GET /graph` 的边上叫 `evidence`，`GET /{id}/triples` 里叫 `source_span`。
 * 只认其中一个，另一处会静默不显示。
 *
 * 回归绊线：抽展曾只读 `evidence`，于是「依据」那一行从来没出现过，
 * 而关系其实 100% 带值。两个名字都要读，顺序固定为先 `source_span` 再 `evidence`。
 */
export function evidenceOf(relation) {
  return relation?.source_span || relation?.evidence || ''
}
