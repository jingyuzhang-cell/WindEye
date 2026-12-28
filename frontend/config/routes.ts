/**
 * @name umi 的路由配置
 * @description 只支持 path,component,routes,redirect,wrappers,name,icon 的配置
 * @param path  path 只支持两种占位符配置，第一种是动态参数 :id 的形式，第二种是 * 通配符，通配符只能出现路由字符串的最后。
 * @param component 配置 location 和 path 匹配后用于渲染的 React 组件路径。可以是绝对路径，也可以是相对路径，如果是相对路径，会从 src/pages 开始找起。
 * @param routes 配置子路由，通常在需要为多个路径增加 layout 组件时使用。
 * @param redirect 配置路由跳转
 * @param wrappers 配置路由组件的包装组件，通过包装组件可以为当前的路由组件组合进更多的功能。 比如，可以用于路由级别的权限校验
 * @param name 配置路由的标题，默认读取国际化文件 menu.ts 中 menu.xxxx 的值，如配置 name 为 login，则读取 menu.ts 中 menu.login 的取值作为标题
 * @param icon 配置路由的图标，取值参考 https://ant.design/components/icon-cn， 注意去除风格后缀和大小写，如想要配置图标为 <StepBackwardOutlined /> 则取值应为 stepBackward 或 StepBackward，如想要配置图标为 <UserOutlined /> 则取值应为 user 或者 User
 * @doc https://umijs.org/docs/guides/routes
 */
export default [
  {
    path: '/user',
    layout: false,
    routes: [
      {
        name: 'login',
        path: '/user/login',
        component: './user/login',
      },
    ],
  },
  {
    path: '/welcome',
    name: 'welcome',
    icon: 'dashboard',
    component: './Welcome',
    hideInMenu: true,
  },
  // ═══════════════════════════════════════════════════════════════════
  // Module A: 知识图谱构建 (Developer A)
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/knowledge-build',
    name: 'knowledge-build',
    icon: 'tool',
    hideInMenu: true,
    routes: [
      {
        path: '/knowledge-build',
        redirect: '/knowledge-build/risk-event',
      },
      {
        path: '/knowledge-build/risk-event',
        name: '风险事件',
        icon: 'thunderbolt',
        component: './KnowledgeBuild/RiskEventPage',
      },
      {
        path: '/knowledge-build/policy-regulation',
        name: '政策法规',
        icon: 'safetyCertificate',
        component: './KnowledgeBuild/PolicyRegulationPage',
      },
    ],
  },
  // ═══════════════════════════════════════════════════════════════════
  // 正式菜单 1：事理知识图谱
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/knowledge-graph',
    name: 'knowledge-graph',
    icon: 'cluster',
    routes: [
      {
        path: '/knowledge-graph',
        redirect: '/knowledge-graph/overview',
      },
      {
        path: '/knowledge-graph/indicator-system',
        name: '演化机理指标体系',
        icon: 'sliders',
        component: './KnowledgeGraph/IndicatorSystem',
        hideInMenu: true,
      },
      {
        path: '/knowledge-graph/overview',
        name: '图谱总览',
        icon: 'cluster',
        component: './KnowledgeGraph/Overview',
      },
      {
        path: '/knowledge-graph/build',
        name: '事理知识图谱构建',
        icon: 'tool',
        component: './KnowledgeGraph/Build',
      },
      {
        path: '/knowledge-graph/feature-kb',
        name: '特征知识库',
        icon: 'dotChart',
        component: './KnowledgeGraph/FeatureKB',
      },
      {
        path: '/knowledge-graph/quality',
        name: '图谱质量评价',
        icon: 'checkCircle',
        component: './KnowledgeGraph/Quality',
      },
    ],
  },
  // ── 旧 URL 兼容（保留，不显示菜单）──
  {
    path: '/knowledge-graph/subject',
    name: 'knowledge-graph-subject',
    icon: 'team',
    component: './SubjectPage',
    hideInMenu: true,
  },
  {
    path: '/knowledge-graph/event',
    name: 'knowledge-graph-event',
    icon: 'thunderbolt',
    component: './EventPage',
    hideInMenu: true,
  },
  {
    path: '/knowledge-graph/feature',
    name: 'knowledge-graph-feature',
    icon: 'dotChart',
    component: './FeaturePage',
    hideInMenu: true,
  },
  {
    path: '/knowledge-graph/regulation',
    name: 'knowledge-graph-regulation',
    icon: 'safetyCertificate',
    component: './RegulationPage',
    hideInMenu: true,
  },
  {
    path: '/community-discovery',
    name: 'community-discovery',
    icon: 'radarChart',
    component: './CommunityDiscovery',
    hideInMenu: true,
  },
  // ═══════════════════════════════════════════════════════════════════
  // Module C: 风险问答 (Developer C)
  // ═══════════════════════════════════════════════════════════════════
  // ── 旧 URL 兼容（保留，不显示菜单）──
  {
    path: '/knowledge-qa',
    name: 'knowledge-qa',
    icon: 'message',
    component: './KnowledgeQA',
    hideInMenu: true,
  },
  {
    path: '/compliance-evaluation',
    name: 'compliance-evaluation',
    icon: 'audit',
    component: './ComplianceEvaluation',
    hideInMenu: true,
  },
  // ═══════════════════════════════════════════════════════════════════
  // 正式菜单 2：协同治理方法
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/governance',
    name: 'governance',
    icon: 'team',
    routes: [
      {
        path: '/governance',
        redirect: '/governance/compliance',
      },
      {
        path: '/governance/compliance',
        name: '合规性指标体系',
        icon: 'audit',
        component: './Governance/Compliance',
      },
      {
        path: '/governance/collaborative-supervision',
        name: '协同监管',
        icon: 'deploymentUnit',
        component: './Governance/CollaborativeSupervision',
      },
      {
        path: '/governance/watchlist',
        name: '监管名单维护',
        icon: 'solution',
        component: './Governance/SupervisionList',
      },
      // ── 旧 URL 兼容（合并前的两个页面，重定向到监管名单维护）──
      {
        path: '/governance/tiered-supervision',
        redirect: '/governance/watchlist',
        hideInMenu: true,
      },
      {
        path: '/governance/sampling',
        redirect: '/governance/watchlist',
        hideInMenu: true,
      },
    ],
  },
  // ═══════════════════════════════════════════════════════════════════
  // 正式菜单 3：数据集构建
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/dataset',
    name: 'dataset',
    icon: 'database',
    routes: [
      {
        path: '/dataset',
        redirect: '/dataset/classification',
      },
      {
        path: '/dataset/classification',
        name: '分层分类分级体系',
        icon: 'partition',
        component: './Dataset/ClassificationSystem',
      },
      {
        path: '/dataset/collection',
        name: '多领域数据采集',
        icon: 'cloudDownload',
        component: './Dataset/DataCollection',
      },
      {
        path: '/dataset/instruction-pipeline',
        name: '多领域微调指令集构建',
        icon: 'deploymentUnit',
        component: './Dataset/InstructionPipeline',
      },
      {
        path: '/dataset/management',
        name: '数据集管理',
        icon: 'database',
        component: './Dataset/Management',
      },
      {
        path: '/dataset/quality',
        name: '数据集质量评价',
        icon: 'pieChart',
        component: './Dataset/Quality',
        hideInMenu: true,
      },
    ],
  },
  // ═══════════════════════════════════════════════════════════════════
  // 正式菜单 4：安全可信评测
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/trusted-evaluation',
    name: 'trusted-evaluation',
    icon: 'safetyCertificate',
    routes: [
      { path: '/trusted-evaluation', redirect: '/trusted-evaluation/poisoning' },

      { path: '/trusted-evaluation/poisoning', name: '数据异常投毒评测', component: './TrustedEvaluation/Poisoning' },
      { path: '/trusted-evaluation/data-fairness', name: '数据公平性评测', component: './TrustedEvaluation/DataFairness' },
      { path: '/trusted-evaluation/data-drift', name: '数据漂移评测', component: './TrustedEvaluation/DataDrift' },
      // { path: '/trusted-evaluation/data-compliance', name: '数据操作合规评测', component: './TrustedEvaluation/DataCompliance' },
      { path: '/trusted-evaluation/llm-jailbreak', name: '算法越狱安全评测', component: './TrustedEvaluation/LlmJailbreak' },
      { path: '/trusted-evaluation/llm-dynamic', name: '算法扰动评测', component: './TrustedEvaluation/LlmDynamic' },
      { path: '/trusted-evaluation/llm-performance', name: '算法性能评测', component: './TrustedEvaluation/LlmPerformance' },
      { path: '/trusted-evaluation/llm-fairness', name: '算法公平性评测', component: './TrustedEvaluation/LlmFairness' },
      { path: '/trusted-evaluation/llm-explainability', name: '算法可解释性评测', component: './TrustedEvaluation/LlmExplainability' },
    ],
  },
  // ═══════════════════════════════════════════════════════════════════
  // 正式菜单 5：系统管理
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/system-admin',
    name: 'system-admin',
    icon: 'setting',
    routes: [
      {
        path: '/system-admin',
        redirect: '/system-admin/audit-logs',
      },
      {
        path: '/system-admin/audit-logs',
        name: '审计日志',
        icon: 'fileSearch',
        component: './SystemAdmin/AuditLogs',
        access: 'canViewAuditLogs',
      },
      {
        path: '/system-admin/api-logs',
        name: 'API日志',
        icon: 'api',
        component: './SystemAdmin/ApiLogs',
        access: 'canViewApiLogs',
      },
    ],
  },
  // ── 旧 URL 兼容（保留，不显示菜单）──
  {
    path: '/system/admin',
    name: 'system',
    icon: 'safetyCertificate',
    component: './System/Admin',
    access: 'canViewSystem',
    hideInMenu: true,
  },
  {
    path: '/system',
    redirect: '/system/admin',
    hideInMenu: true,
  },
  {
    path: '/system/users',
    component: './System/Users',
    access: 'canManageUsers',
    hideInMenu: true,
  },
  {
    path: '/system/roles',
    component: './System/Roles',
    access: 'canManageRoles',
    hideInMenu: true,
  },
  {
    path: '/system/permissions',
    component: './System/Permissions',
    access: 'canManageRoles',
    hideInMenu: true,
  },
  {
    path: '/system/audit-logs',
    component: './System/AuditLogs',
    access: 'canViewAuditLogs',
    hideInMenu: true,
  },
  {
    path: '/system/api-logs',
    component: './System/ApiLogs',
    access: 'canViewApiLogs',
    hideInMenu: true,
  },
  // ═══════════════════════════════════════════════════════════════════
  // End module routes
  // ═══════════════════════════════════════════════════════════════════
  {
    path: '/',
    redirect: '/knowledge-graph/overview',
  },
  {
    component: '404',
    layout: false,
    path: './*',
  },
];
