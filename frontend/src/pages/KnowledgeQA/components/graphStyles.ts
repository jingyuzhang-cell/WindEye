// Shared graph color constants — imported by both EnhancedGraphPanel and LegendPanel

/**
 * 统一节点名称设计：按类型选择数据库字段作为名称（绝不使用节点 id 作为名称）。
 *
 * 每个前端显示类型有自己的字段优先级：
 *  - COMPANY/SECURITY/PFUND/PFCOMPANY → COMPANY_NM → SECURITY_NM → name → title
 *  - PERSON                          → PERSON_NM → name → title
 *  - EVENT                           → title → event_name → e_text → text → name
 *  - TIME                            → 标准化时间 → 標準化時間 → name → TIME_TYPE → prop
 *  - RiskFeature                     → feature_nm → name
 *  - RiskFactor                      → factor_nm → name → definition
 *  - Regulation/Law                  → regulation_name → name → title
 *  - 治理层小类型                      → name → title
 *  - EntityAlias                     → canonical_name → normalized_alias → alias
 *
 * 所有图谱视图与 store 必须使用本函数，禁止各处自行写回退链。
 */
export const NODE_NAME_FIELD_PRIORITY: Record<string, string[]> = {
  COMPANY: ['COMPANY_NM', 'SECURITY_NM', 'name', 'title', 'label'],
  PERSON: ['PERSON_NM', 'name', 'title', 'label'],
  EVENT: ['title', 'event_name', 'e_text', 'text', 'name', 'label'],
  SUB_EVENT: ['title', 'name', 'label'],
  TIME: ['标准化时间', '標準化時間', 'name', 'TIME_TYPE', 'prop', 'label'],
  RiskFeature: ['feature_nm', 'name', 'title', 'label'],
  RiskFactor: ['factor_nm', 'name', 'definition', 'label'],
  Action: ['name', 'title', 'label'],
  Regulation: ['regulation_name', 'name', 'title', 'label'],
  Law: ['regulation_name', 'name', 'title', 'label'],
  Actor: ['name', 'title', 'label'],
  Account: ['name', 'title', 'label'],
  Means: ['name', 'title', 'label'],
  AdvantageHolder: ['name', 'title', 'label'],
  DisadvantageHolder: ['name', 'title', 'label'],
  Influence: ['name', 'title', 'label'],
  Advantage: ['name', 'title', 'label'],
  Chapter: ['name', 'title', 'label'],
  Section: ['name', 'title', 'label'],
  Responsibility: ['name', 'title', 'label'],
  PartyWithResponsibility: ['name', 'title', 'label'],
  RegulatoryAuthority: ['REGULATOR_NM', 'name', 'title', 'label'],
  REGULATOR: ['REGULATOR_NM', 'name', 'title', 'label'],
  Restriction: ['name', 'title', 'label'],
  PunishmentMeasure: ['name', 'title', 'label'],
  Punishment: ['name', 'title', 'label'],
  Violation: ['name', 'title', 'label'],
  Title: ['name', 'title', 'label'],
  Institution: ['name', 'COMPANY_NM', 'title', 'label'],
  EntityAlias: ['canonical_name', 'normalized_alias', 'alias', 'label'],
  Entity: ['COMPANY_NM', 'PERSON_NM', 'name', 'title', 'label'],
  NODE: ['COMPANY_NM', 'PERSON_NM', 'name', 'title', 'label'],
}

/** 从节点的 type/entity_type/labels 推断前端显示类型键；无法推断时返回空串。 */
export function resolveNodeTypeKey(node: any): string {
  const t = node?.type || node?.entity_type || node?.entityType
  if (typeof t === 'string' && t.trim()) return t.trim()
  const labels = node?.labels
  if (Array.isArray(labels)) {
    const CONCRETE = ['COMPANY', 'Company', 'PERSON', 'EVENT', 'Event', 'SUB_EVENT', 'TIME',
      'RiskFeature', 'RiskFactor', 'Action', 'Regulation', 'Law', 'Actor', 'Account', 'Means',
      'AdvantageHolder', 'DisadvantageHolder', 'Influence', 'Advantage', 'Chapter', 'Section',
      'Responsibility', 'PartyWithResponsibility', 'RegulatoryAuthority', 'REGULATOR',
      'Restriction', 'PunishmentMeasure', 'Punishment', 'Violation', 'Title', 'Institution', 'EntityAlias']
    for (const lb of labels) {
      const s = String(lb)
      if (CONCRETE.includes(s)) return s
    }
    for (const lb of labels) {
      const s = String(lb)
      if (s === 'SECURITY' || s === 'PFUND' || s === 'PFCOMPANY') return 'COMPANY'
    }
  }
  return ''
}

/** Neo4j elementId 形态（如 4:a339...:1547290）不能作为名称。 */
const isElementId = (s: string) => /^\d+:[0-9a-fA-F-]+:\d+$/.test(s)

/** 从节点对象或 properties 中读取字段值（数组过滤纯 ID 后拼接）。 */
function readNodeField(node: any, key: string): string {
  const props = node?.properties || {}
  const v = node?.[key] ?? props[key]
  if (Array.isArray(v)) {
    return v
      .map((x: any) => String(x ?? '').trim())
      .filter((x: string) => x && !isElementId(x) && !/^[\d\s.\-:/]+$/.test(x))
      .join('、')
      .trim()
  }
  if (v && typeof v === 'object') return ''
  return v === undefined || v === null ? '' : String(v).trim()
}

const GENERIC_NAME_FIELDS = ['COMPANY_NM', 'PERSON_NM', 'SECURITY_NM', 'name', 'title', 'zh_name',
  'regulation_name', 'event_name', 'feature_nm', 'factor_nm', 'e_text', 'canonical_name', 'label']

/**
 * 查找节点第一个有效的名称字段。
 * 返回 { field, value }；若节点没有任何名称字段（仅有业务 id / 内部 elementId），返回 null。
 * 调用方据此判断节点是否“可命名”——无名称字段的节点在报告中应隐藏。
 */
export function resolveNodeNameField(node: any): { field: string; value: string } | null {
  if (!node || typeof node !== 'object') return null
  const typeKey = resolveNodeTypeKey(node)
  const priorities = typeKey ? NODE_NAME_FIELD_PRIORITY[typeKey] : null
  const fields = priorities ? [...priorities, ...GENERIC_NAME_FIELDS] : GENERIC_NAME_FIELDS
  const seen = new Set<string>()
  for (const key of fields) {
    if (seen.has(key)) continue
    seen.add(key)
    const v = readNodeField(node, key)
    if (v && !isElementId(v)) return { field: key, value: v }
  }
  return null
}

/** 统一节点显示名解析：按类型字段优先级取值，兜底用类型中文名（不使用节点 id）。 */
export function getNodeDisplayName(node: any): string {
  if (!node) return '未命名实体'
  const found = resolveNodeNameField(node)
  if (found) return found.value
  const typeKey = resolveNodeTypeKey(node)
  const typeLabel = typeKey ? (NODE_TYPE_LABELS[typeKey] || typeKey) : '未命名实体'
  const bizId = readNodeField(node, 'id')
  return bizId && /^e_\d+$/.test(bizId) ? `${typeLabel}·${bizId}` : typeLabel
}

/** 节点名称超过 maxLen 字时截断并加省略号。 */
export function truncateNodeName(name: string | null | undefined, maxLen = 20): string {
  const s = String(name || '').trim()
  return s.length > maxLen ? `${s.slice(0, maxLen)}…` : s
}

/** Resolve a raw relationship type to its Chinese display label. */
export function resolveRelationLabel(rel: string | null | undefined): string {
  if (!rel) return '关联'
  return RELATION_LABELS[rel] || rel
}

/** Resolve a raw node type to its Chinese display label. */
export function resolveNodeTypeLabel(type: string | null | undefined): string {
  if (!type) return '未知'
  return NODE_TYPE_LABELS[type] || type
}

export const NODE_TYPE_COLORS: Record<string, string> = {
  COMPANY: '#1890ff', PERSON: '#722ed1', EVENT: '#f5222d',
  SUB_EVENT: '#f5222d', TIME: '#8c8c8c', RiskFeature: '#52c41a',
  RiskFactor: '#52c41a', Action: '#8c8c8c', Regulation: '#faad14', Law: '#faad14',
  Entity: '#8c8c8c', NODE: '#8c8c8c', EntityAlias: '#bfbfbf',
  BANK: '#1890ff', INSURANCE: '#13c2c2', TRUST: '#2f54eb', FUND: '#2f54eb',
  SECURITY: '#1890ff', PFCOMPANY: '#1890ff', PFUND: '#2f54eb',
  REGULATOR: '#faad14', EXCHANGE: '#faad14',
  LEGAL_REP: '#722ed1', DIRECTOR: '#722ed1', SUPERVISOR: '#722ed1',
  EXECUTIVE: '#722ed1', PLATFORM: '#8c8c8c', AI_PROVIDER: '#8c8c8c',
  Actor: '#1890ff', Account: '#8c8c8c',
  SubEvent: '#f5222d', Means: '#fa8c16',
  AdvantageHolder: '#52c41a', DisadvantageHolder: '#f5222d',
  Influence: '#fa8c16', Advantage: '#52c41a',
  Chapter: '#faad14', Section: '#faad14',
  Responsibility: '#f5222d', PartyWithResponsibility: '#722ed1',
  RegulatoryAuthority: '#faad14', Restriction: '#f5222d',
  PunishmentMeasure: '#f5222d', Punishment: '#f5222d',
  Violation: '#f5222d', Title: '#8c8c8c',
  Institution: '#1890ff', Company: '#1890ff', Event: '#f5222d',
}

export const NODE_TYPE_LABELS: Record<string, string> = {
  COMPANY: '企业', PERSON: '人物', EVENT: '事件', SUB_EVENT: '子事件',
  TIME: '时间', RiskFeature: '风险特征', RiskFactor: '风险因子',
  Action: '操作', Regulation: '法规', Law: '法律',
  Entity: '实体', NODE: '图谱节点', EntityAlias: '实体别名',
  BANK: '银行', INSURANCE: '保险', TRUST: '信托', FUND: '基金',
  SECURITY: '证券', PFCOMPANY: '私募公司', PFUND: '私募基金',
  REGULATOR: '监管机构', EXCHANGE: '交易所',
  LEGAL_REP: '法定代表人', DIRECTOR: '董事',
  SUPERVISOR: '监事', EXECUTIVE: '高管',
  PLATFORM: '平台', AI_PROVIDER: 'AI服务商',
  Actor: '参与主体', Account: '账户',
  SubEvent: '子事件', Means: '手段',
  AdvantageHolder: '优势持有方', DisadvantageHolder: '劣势承受方',
  Influence: '影响', Advantage: '优势',
  Chapter: '章节', Section: '条款',
  Responsibility: '责任', PartyWithResponsibility: '责任主体',
  RegulatoryAuthority: '监管机构', Restriction: '限制',
  PunishmentMeasure: '处罚措施', Punishment: '处罚',
  Violation: '违规行为', Title: '标题',
  Institution: '机构', Company: '企业', Event: '事件',
}

export const RELATION_LABELS: Record<string, string> = {
  INVEST: '投资', GUARANTEE: '担保', WORK: '任职', CONTROLLER: '控制',
  CONTROL: '控制', MANAGER: '管理', TRUSTEE: '受托',
  MENTION: '涉及', TRIGGERS: '触发', REFLECTS: '反映',
  COMPLIES_WITH: '合规', CAUSE: '因果', BELONG: '归属',
  TRANSACTION: '交易', WARNING: '预警', RELATED: '关联',
  ISSUE: '发行', BRANCH: '分支机构', CUSTOMER: '客户',
  SUE: '诉讼', JOINDER: '参股', PARTICIPATE_IN: '参与',
  COOPERATE: '合作', SERVE: '服务', PUNISH: '处罚',
  FRAUD: '欺诈', EXECUTED: '执行', SUPPLIER: '供应商',
  REGULATE: '监管', REGULATES: '监管', CONSULTANT: '顾问',
  RELATED_TO: '关联', CONTAINS: '包含',
  HAS_RESPONSIBLE_PARTY: '包含责任方', HAS_REGULATOR: '包含监管机构',
  BASED_ON: '依据', FULFILLS: '履行', EXECUTES: '执行',
  SUBJECT_TO: '受限于', IN_ACCORDANCE_WITH: '依照',
  HOLDS_POSITION: '任职', OCCURRED_AT: '发生于',
  CONSTITUTES: '构成', MAPS_TO_REGULATION: '映射法规',
  EXECUTIVE: '高管', LEGAL_PERSON: '法定代表人',
  '产生': '产生', '任职': '任职', '任職': '任职',
  '依据': '依据', '依照': '依照', '侵害': '侵害',
  '做出': '做出', '具有': '具有', '包含': '包含',
  '包含主体': '包含主体', '包含受害主体': '包含受害主体',
  '包含监管机构': '包含监管机构', '包含责任方': '包含责任方',
  '包含违规主体': '包含违规主体', '反转': '反转',
  '发生于': '发生于', '受到': '受到', '受到处罚': '受到处罚',
  '受限于': '受限于', '因果': '因果', '处以': '处以',
  '实施': '实施', '履行': '履行', '应当': '应当',
  '执行': '执行', '控制': '控制',
  '旨在导致': '旨在导致', '时序': '时序', '映射法规': '映射法规',
  '時序': '时序', '条件': '条件', '构成': '构成',
  '條件': '条件', '發生於': '发生于', '监管': '监管',
  '触发': '触发', '针对': '针对', '需借助': '需借助',
}

export const EDGE_COLORS: Record<string, string> = {
  INVEST: '#1890ff', GUARANTEE: '#faad14', WORK: '#722ed1',
  CONTROLLER: '#722ed1', CONTROL: '#722ed1', MANAGER: '#722ed1',
  TRUSTEE: '#eb2f96', EXECUTIVE: '#722ed1', LEGAL_PERSON: '#722ed1',
  MENTION: '#f5222d', TRIGGERS: '#f5222d', CAUSE: '#fa541c',
  REFLECTS: '#fa8c16', COMPLIES_WITH: '#722ed1', BELONG: '#52c41a',
  TRANSACTION: '#faad14', WARNING: '#f5222d', RELATED: '#8c8c8c',
  ISSUE: '#1890ff', BRANCH: '#13c2c2', CUSTOMER: '#8c8c8c',
  SUE: '#f5222d', JOINDER: '#2f54eb', PARTICIPATE_IN: '#2f54eb',
  COOPERATE: '#52c41a', SERVE: '#8c8c8c', PUNISH: '#f5222d',
  FRAUD: '#f5222d', EXECUTED: '#fa8c16', SUPPLIER: '#8c8c8c',
  REGULATE: '#faad14', REGULATES: '#faad14', CONSULTANT: '#8c8c8c',
  RELATED_TO: '#8c8c8c', CONTAINS: '#fa8c16',
  HAS_RESPONSIBLE_PARTY: '#f5222d', HAS_REGULATOR: '#faad14',
  BASED_ON: '#13c2c2', FULFILLS: '#52c41a', EXECUTES: '#fa8c16',
  SUBJECT_TO: '#13c2c2', IN_ACCORDANCE_WITH: '#13c2c2',
  HOLDS_POSITION: '#722ed1', OCCURRED_AT: '#8c8c8c',
  CONSTITUTES: '#52c41a', MAPS_TO_REGULATION: '#faad14',
}

export const RISK_LEVEL_VISUAL: Record<string, { border: string; bg: string; label: string }> = {
  high:   { border: '#f5222d', bg: '#FFF2F0', label: '高风险' },
  medium: { border: '#faad14', bg: '#FFFBE6', label: '中风险' },
  low:    { border: '#52c41a', bg: '#F6FFED', label: '低风险' },
}

export const COMMUNITY_COLORS = [
  '#5B8FF9', '#5AD8A6', '#F6BD16', '#E8684A', '#9270CA',
  '#6DC8EC', '#FF9D4D', '#269A99', '#FF99C3', '#5D7092',
]
