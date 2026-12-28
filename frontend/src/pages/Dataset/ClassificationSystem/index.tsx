import {
  AppstoreOutlined,
  BarChartOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  RocketOutlined,
} from '@ant-design/icons';
import { PageContainer } from '@ant-design/pro-components';
import {
  Card,
  Col,
  Descriptions,
  Row,
  Space,
  Steps,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import React from 'react';

/**
 * 3.1 数据资源分层分类分级体系
 *
 * 内容来源：《课题1 中期专题科技报告》5.3.3 节（数据资源分层分类分级体系构建）：
 * - 5.3.3.1 数据分层体系构建 —— 表 5-1 数据分层定义
 * - 5.3.3.2 数据分类体系构建 —— 表 5-2 数据分类体系（按业务属性）
 * - 5.3.3.3 数据分级体系构建 —— 表 5-3 数据分级体系
 * 三维标签治理框架：分层（DataLayer 4 级）、分类（DataCategory 9 主类）、分级（DataGrade L1-L4）。
 */

const { Paragraph, Text, Title } = Typography;

// ── 表 5-1 数据分层定义 ────────────────────────────────────────────────

interface LayerRow {
  key: string;
  layer: string;
  en: string;
  definition: string;
  examples: string;
  value: string;
  icon: React.ReactNode;
  color: string;
}

const LAYERS: LayerRow[] = [
  {
    key: 'raw',
    layer: '原始级数据',
    en: 'DataLayer-L1',
    definition: '未经过任何加工的源头数据。',
    examples: '数据库原始记录、API 接口流数据、系统日志等',
    value: '保证数据的完整性与可追溯性，满足合规审计需求',
    icon: <DatabaseOutlined />,
    color: '#8c8c8c',
  },
  {
    key: 'stat',
    layer: '统计级数据',
    en: 'DataLayer-L2',
    definition: '对原始数据进行清洗、标准化和基础聚合（如 SUM、COUNT、AVG）后的数据。',
    examples: '日交易量统计、行业分布报表',
    value: '提升查询性能，支持运营与监管报表',
    icon: <BarChartOutlined />,
    color: '#1677ff',
  },
  {
    key: 'computed',
    layer: '计算级数据',
    en: 'DataLayer-L3',
    definition: '经复杂模型或算法处理后的派生数据。',
    examples: '信用评分模型输出、股价波动率预测',
    value: '通过模型挖掘，赋予数据预测性与个性化洞察',
    icon: <ExperimentOutlined />,
    color: '#722ed1',
  },
  {
    key: 'applied',
    layer: '应用级数据',
    en: 'DataLayer-L4',
    definition: '面向具体业务场景封装后的最终数据形态。',
    examples: '风险预警信号、自动化交易指令',
    value: '直接驱动业务决策与操作，屏蔽底层技术复杂性',
    icon: <RocketOutlined />,
    color: '#13c2c2',
  },
];

const LAYER_METHOD_STEPS = [
  {
    title: '数据源识别',
    description: '采集原始数据源（交易日志、公告文本、API 流、第三方数据），识别数据类型（结构化 / 非结构化 / 半结构化）。',
  },
  {
    title: '加工深度判断',
    description: '判断是否经过聚合、建模、推理、指令化输出等处理：无加工→原始级；聚合统计→统计级；模型计算→计算级；决策应用→应用级。',
  },
  {
    title: '数据价值评估',
    description: '通过数据价值评估指标（信息熵、更新频率、引用次数）验证层级划分合理性。',
  },
  {
    title: '元数据标注与登记',
    description: '在数据管理平台中登记层级标签（layer_tag），实现层级追踪。',
  },
];

// ── 表 5-2 数据分类体系（按业务属性） ─────────────────────────────────

interface CategoryRow {
  key: string;
  main: string;
  subExamples: string;
  compliance: string;
}

const CATEGORIES: CategoryRow[] = [
  {
    key: 'finance',
    main: '财务数据',
    subExamples: '资产负债表、现金流量表、审计报告',
    compliance: '《企业会计准则》第 30 号',
  },
  {
    key: 'operation',
    main: '经营数据',
    subExamples: '产能利用率、供应链图谱、客户留存率',
    compliance: '《反垄断法》第 20 条',
  },
  {
    key: 'rating',
    main: '评级数据',
    subExamples: '主体信用评级、ESG 评分、债券违约概率',
    compliance: '《信贷资产评级规范》JR/T 0065-2020',
  },
  {
    key: 'market',
    main: '市场数据',
    subExamples: '实时行情、委托簿深度、波动率曲面',
    compliance: '《证券期货业数据模型》JR/T 0175-2020',
  },
  {
    key: 'news',
    main: '新闻数据',
    subExamples: '财经快讯、舆情情感分析、突发事件报道',
    compliance: '《网络信息内容生态治理规定》第 11 条',
  },
  {
    key: 'tax',
    main: '工商税务数据',
    subExamples: '股权穿透图、纳税申报表、行政处罚记录',
    compliance: '《税收征收管理法》第 25 条',
  },
  {
    key: 'litigation',
    main: '司法诉讼数据',
    subExamples: '失信被执行人、知识产权诉讼、合同纠纷案由',
    compliance: '《最高人民法院司法公开规定》',
  },
  {
    key: 'integrity',
    main: '诚信处罚数据',
    subExamples: '监管警示函、市场禁入名单、反洗钱处罚',
    compliance: '《证券期货市场诚信监督管理办法》第 8 条',
  },
  {
    key: 'macro',
    main: '宏中观数据',
    subExamples: 'GDP 增长率、PPI 指数、产业链景气度',
    compliance: '《国民经济行业分类》GB/T 4754-2017',
  },
];

const CATEGORY_FLOW_STEPS = [
  {
    title: '特征提取',
    description: '对结构化数据读取字段名称、指标口径、表名等元信息；对非结构化数据（文本/公告/新闻）提取关键词、实体关系（如企业名称、财务指标）。',
  },
  {
    title: '语义识别',
    description: '使用预训练语言模型（如 BERT、RoBERTa）进行文本语义嵌入；利用向量相似度判断数据所属领域。',
  },
  {
    title: '知识图谱映射',
    description: '在 Neo4j 中建立"数据项—业务概念—标准法规"三层节点；通过关系边（RDF 三元组）将数据映射到具体业务类别。',
  },
  {
    title: '规则匹配与模型融合',
    description: '结合关键词规则（如财务术语、司法关键词表），与机器学习分类模型结果进行置信度加权；当置信度低于阈值时触发人工复核。',
  },
  {
    title: '标注与管理',
    description: '在元数据管理系统中记录字段 category_tag；支持多标签分类，以便交叉分析。',
  },
];

// ── 表 5-3 数据分级体系 ────────────────────────────────────────────────

interface GradeRow {
  key: string;
  grade: string;
  shortName: string;
  target: string;
  definition: string;
  protection: string;
  examples: string;
  color: string;
}

const GRADES: GradeRow[] = [
  {
    key: 'L1',
    grade: '非敏感数据（L1）',
    shortName: '非敏感数据',
    target: '危害对象：无',
    definition: '可公开获取且无损害风险。公开后不会对任何个体、组织或国家造成损害。',
    protection: '基础访问控制',
    examples: '公开财报摘要、行业研报',
    color: 'green',
  },
  {
    key: 'L2',
    grade: '用户隐私数据（L2）',
    shortName: '用户隐私数据',
    target: '危害对象：个人',
    definition: '含个人身份 / 行为信息（需去标识化）。主要侵害个人隐私权、财产安全，可能导致个人受到骚扰或歧视。',
    protection: '匿名化处理 + 权限审批',
    examples: '客户交易记录、风险评估问卷',
    color: 'blue',
  },
  {
    key: 'L3',
    grade: '商业秘密数据（L3）',
    shortName: '商业秘密数据',
    target: '危害对象：企业',
    definition: '具有商业价值的保密信息（泄露造成经济损失）。导致企业经济利益受损、竞争优势丧失，影响其持续经营能力。',
    protection: '加密存储 + 操作审计',
    examples: '量化策略源码、未公开并购方案',
    color: 'orange',
  },
  {
    key: 'L4',
    grade: '国家机密数据（L4）',
    shortName: '国家机密数据',
    target: '危害对象：国家安全与公共利益',
    definition: '涉及国家安全或市场稳定的核心数据。泄露会严重危害国家经济、金融稳定乃至国家安全。',
    protection: '物理隔离 + 量子加密',
    examples: '系统重要性机构风险敞口',
    color: 'red',
  },
];

const GRADING_RULES = [
  '影响对象为"行业"，且影响范围是"多个行业"，影响程度为严重的，该类数据定为 4 级（L4）。',
  '影响对象为公司机构、客户，影响程度为严重的，该类数据定为 3 级（L3）。',
  '影响对象为公司机构、客户，影响程度为中等、轻微的，该类数据定为 2 级（L2）。',
  '无损害影响的定为 1 级（L1）。',
];

// ── 页面 ──────────────────────────────────────────────────────────────

const ClassificationSystemPage: React.FC = () => {
  return (
    <PageContainer
      title="数据资源分层分类分级体系"
      subTitle="DataLayer × DataCategory × DataGrade 三维标签治理框架"
    >
      <Row gutter={[16, 16]} style={{ marginBottom: 16 }}>
        {[
          {
            title: '数据分层 DataLayer',
            count: '4',
            unit: '级',
            desc: '原始级 → 统计级 → 计算级 → 应用级（按生命周期加工深度）',
            icon: <DatabaseOutlined style={{ fontSize: 28, color: '#1677ff' }} />,
          },
          {
            title: '数据分类 DataCategory',
            count: '9',
            unit: '大主类',
            desc: '财务 / 经营 / 评级 / 市场 / 新闻 / 工商税务 / 司法诉讼 / 诚信处罚 / 宏中观',
            icon: <AppstoreOutlined style={{ fontSize: 28, color: '#722ed1' }} />,
          },
          {
            title: '数据分级 DataGrade',
            count: 'L1-L4',
            unit: '',
            desc: '非敏感 / 用户隐私 / 商业秘密 / 国家机密（按泄露危害程度）',
            icon: <ExperimentOutlined style={{ fontSize: 28, color: '#fa541c' }} />,
          },
        ].map((item) => (
          <Col xs={24} md={8} key={item.title}>
            <Card size="small">
              <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                {item.icon}
                <div>
                  <Text style={{ fontSize: 12 }}>
                    {item.title}
                  </Text>
                  <div style={{ fontSize: 24, fontWeight: 600, lineHeight: 1.2 }}>
                    {item.count}
                    <Text style={{ fontSize: 14, marginLeft: 2 }}>
                      {item.unit}
                    </Text>
                  </div>
                </div>
              </div>
              <Paragraph style={{ marginBottom: 0, marginTop: 8, fontSize: 12 }}>
                {item.desc}
              </Paragraph>
            </Card>
          </Col>
        ))}
      </Row>

      <Tabs
        defaultActiveKey="layer"
        items={[
          {
            key: 'layer',
            label: '5.3.3.1 数据分层体系',
            children: (
              <>
                <Card title="表 5-1 数据分层定义" size="small" style={{ marginBottom: 16 }}>
                  <Paragraph style={{ marginBottom: 12 }}>
                    依据数据在生命周期中的处理深度与价值层次，结合资本市场业务逻辑，将数据划分为四个层级。
                  </Paragraph>
                  <Table<LayerRow>
                    rowKey="key"
                    dataSource={LAYERS}
                    pagination={false}
                    size="middle"
                    columns={[
                      {
                        title: '分层',
                        dataIndex: 'layer',
                        key: 'layer',
                        width: 180,
                        render: (_, record) => (
                          <Space>
                            <span style={{ color: record.color, fontSize: 16 }}>{record.icon}</span>
                            <Space direction="vertical" size={0}>
                              <Text strong>{record.layer}</Text>
                              <Text style={{ fontSize: 11 }}>
                                {record.en}
                              </Text>
                            </Space>
                          </Space>
                        ),
                      },
                      {
                        title: '定义',
                        dataIndex: 'definition',
                        key: 'definition',
                        width: 300,
                      },
                      {
                        title: '示例',
                        dataIndex: 'examples',
                        key: 'examples',
                        width: 220,
                        render: (v: string) => (
                          <Text style={{ fontSize: 12 }}>
                            {v}
                          </Text>
                        ),
                      },
                      {
                        title: '核心价值',
                        dataIndex: 'value',
                        key: 'value',
                      },
                    ]}
                  />
                </Card>

                <Card title="分层方法" size="small">
                  <Steps
                    direction="vertical"
                    size="small"
                    current={-1}
                    items={LAYER_METHOD_STEPS.map((s) => ({ title: s.title, description: s.description }))}
                  />
                </Card>
              </>
            ),
          },
          {
            key: 'category',
            label: '5.3.3.2 数据分类体系',
            children: (
              <>
                <Card title="构建依据" size="small" style={{ marginBottom: 16 }}>
                  <Descriptions column={1} size="small">
                    <Descriptions.Item label="法规与合规性依据">
                      数据分类体系必须遵循的法律底线与行业准绳。分类方案中的每一个主类，都严格对标国家及行业监管机构发布的法律法规与标准规范：财务数据依据《企业会计准则》、经营数据关联《反垄断法》经营者集中条款、市场数据遵循《证券期货业数据模型》等行业技术标准、新闻数据符合《网络信息内容生态治理规定》、工商税务数据对应《税收征收管理法》、诚信处罚数据依据《证券期货市场诚信监督管理办法》专门管理。
                    </Descriptions.Item>
                    <Descriptions.Item label="业务与领域性依据">
                      分类结构深度映射资本市场核心的业务领域与价值链活动（投资研究、风险管理、客户服务、监管报送等核心业务职能），使业务人员能够直观地理解和使用数据，确保数据资产被业务部门快速定位、理解与应用，打破技术数据与业务应用之间的鸿沟。
                    </Descriptions.Item>
                  </Descriptions>
                </Card>

                <Card title="表 5-2 数据分类体系（按业务属性）" size="small" style={{ marginBottom: 16 }}>
                  <Table<CategoryRow>
                    rowKey="key"
                    dataSource={CATEGORIES}
                    pagination={false}
                    size="middle"
                    columns={[
                      {
                        title: '主类',
                        dataIndex: 'main',
                        key: 'main',
                        width: 140,
                        render: (v: string) => <Text strong>{v}</Text>,
                      },
                      {
                        title: '子类示例',
                        dataIndex: 'subExamples',
                        key: 'subExamples',
                      },
                      {
                        title: '合规依据',
                        dataIndex: 'compliance',
                        key: 'compliance',
                        width: 300,
                        render: (v: string) => (
                          <Text style={{ fontSize: 12 }}>
                            {v}
                          </Text>
                        ),
                      },
                    ]}
                  />
                </Card>

                <Card title="分类流程" size="small">
                  <Steps
                    direction="vertical"
                    size="small"
                    current={-1}
                    items={CATEGORY_FLOW_STEPS.map((s) => ({ title: s.title, description: s.description }))}
                  />
                </Card>
              </>
            ),
          },
          {
            key: 'grade',
            label: '5.3.3.3 数据分级体系',
            children: (
              <>
                <Card title="表 5-3 数据分级体系" size="small" style={{ marginBottom: 16 }}>
                  <Paragraph style={{ marginBottom: 12 }}>
                    数据分级是数据安全治理的基石，核心在于根据数据一旦遭到篡改、破坏、泄露或非法利用后可能造成的
                    <Text strong>危害程度</Text>划分安全等级，根本依据是潜在影响与危害对象。
                  </Paragraph>
                  <Table<GradeRow>
                    rowKey="key"
                    dataSource={GRADES}
                    pagination={false}
                    size="middle"
                    columns={[
                      {
                        title: '级别',
                        dataIndex: 'grade',
                        key: 'grade',
                        width: 170,
                        render: (_, record) => (
                          <Space direction="vertical" size={2}>
                            <Tag color={record.color} style={{ fontSize: 13 }}>
                              {record.grade}
                            </Tag>
                            <Text style={{ fontSize: 11 }}>
                              {record.target}
                            </Text>
                          </Space>
                        ),
                      },
                      {
                        title: '定义',
                        dataIndex: 'definition',
                        key: 'definition',
                      },
                      {
                        title: '防护要求',
                        dataIndex: 'protection',
                        key: 'protection',
                        width: 170,
                      },
                      {
                        title: '典型数据',
                        dataIndex: 'examples',
                        key: 'examples',
                        width: 180,
                        render: (v: string) => (
                          <Text style={{ fontSize: 12 }}>
                            {v}
                          </Text>
                        ),
                      },
                    ]}
                  />
                </Card>

                <Card title="分级依据" size="small" style={{ marginBottom: 16 }}>
                  <Descriptions column={1} size="small" labelStyle={{ width: 130 }}>
                    <Descriptions.Item label="法规依据（强制性外部约束）">
                      上位法：《中华人民共和国数据安全法》《中华人民共和国个人信息保护法》明确数据分类分级基本制度；行业标准：《金融数据安全 数据安全分级指南》（JR/T 0197—2020）等提供具体分级标准与操作指引；《网络信息内容生态治理规定》对新闻、舆情等数据内容提出管理要求。
                    </Descriptions.Item>
                    <Descriptions.Item label="内容依据（客体属性标准）">
                      是否包含个人身份信息（PII，如身份证号、生物识别、账户信息）→ 判定 L2 的关键特征；是否具有商业价值与保密性（未公开财务数据、核心技术、量化策略、客户名单）→ 判定 L3 的核心依据；是否涉及国家经济命脉与安全（系统重要性机构风险敞口、未公开重大政策动向）→ 判定 L4 的根本特征；数据精度与粒度：更高精度的数据（个体交易记录）比聚合数据（行业统计均值）级别更高。
                    </Descriptions.Item>
                    <Descriptions.Item label="管理依据（防护联动）">
                      分级与防护措施差异化联动：L1 基础访问控制；L2 去标识化 / 匿名化 + 严格访问权限审批；L3 加密存储 + 全操作记录审计；L4 物理隔离、量子加密等最高级别保护。通过科学分级避免低级别数据过度防护造成资源浪费、防止高级别数据防护不足带来安全风险。
                    </Descriptions.Item>
                  </Descriptions>
                </Card>

                <Card title="分级方法（四步定级）" size="small">
                  <Steps
                    direction="vertical"
                    size="small"
                    current={-1}
                    style={{ marginBottom: 16 }}
                    items={[
                      { title: '第一步：确定影响对象', description: '确定数据安全属性（完整性、保密性、可用性）遭到破坏后可能影响的对象，包括行业、机构、客户。' },
                      { title: '第二步：确定影响范围', description: '确定影响范围，包括多个行业、行业内多个机构、本机构。' },
                      { title: '第三步：确定影响程度', description: '确定影响程度，包括严重、中等、轻微、无。' },
                      { title: '第四步：综合三要素定级', description: '综合影响对象、影响范围、影响程度，按下列规则定级。' },
                    ]}
                  />
                  <Title level={5} style={{ fontSize: 14 }}>
                    定级规则
                  </Title>
                  <ol style={{ margin: 0, paddingLeft: 20 }}>
                    {GRADING_RULES.map((rule) => (
                      <li key={rule} style={{ marginBottom: 4 }}>
                        <Text style={{ fontSize: 13 }}>{rule}</Text>
                      </li>
                    ))}
                  </ol>
                </Card>
              </>
            ),
          },
        ]}
      />
    </PageContainer>
  );
};

export default ClassificationSystemPage;
