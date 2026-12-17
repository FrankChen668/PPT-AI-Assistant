import { apiRequest } from './client'

export interface TemplateCategory { id: string; label?: string; template_ids: string[] }
export interface TemplateRecord {
  id: string
  label?: string
  summary?: string
  tone?: string
  category?: string
  [key: string]: unknown
}
export interface TemplateGalleryData {
  templates: TemplateRecord[]
  categories: TemplateCategory[]
  quick_lookup: Record<string, string[]>
}

export function listTemplates() {
  return apiRequest<TemplateGalleryData>('/api/templates')
}

const categoryLabels: Record<string, string> = { brand: '品牌风格', general: '通用风格', scenario: '场景专用', government: '政企模板', special: '特殊风格' }
const sceneLabels: Record<string, string> = {
  strategy: '战略', board: '董事会', general_business: '商务', technology: '科技', government: '政企', academic: '学术', medical: '医疗', psychology: '心理', finance: '金融', certification: '认证', energy: '能源', creative: '创意',
}
const templateLabels: Record<string, [string, string, string]> = {
  academic_defense: ['学术答辩', '学术答辩、科研汇报与项目申报', '专业严谨，科研导向'], ai_ops: ['企业数智', '电信 AI 运营架构、IT 系统总览等高密度场景', '信息密集，结构化模块布局'], anthropic: ['Anthropic 风格', 'AI/大模型知识分享与产品发布', '科技前卫，结论先行'], exhibit: ['Exhibit 风格', '结论先行 + 要点框，数据驱动战略报告', '高级权威，数据驱动'], google_style: ['Google 风格', '年报与技术分享', '专业现代，简洁克制'], government_blue: ['政务蓝', '智慧治理与数字化转型报告', '大气，科技感政务'], government_red: ['政务红', '政务报告与党建场景', '庄重权威，政务风'], mckinsey: ['麦肯锡风格', '战略咨询与投资分析', '数据驱动，结构化思维'], medical_university: ['医学汇报', '医学报告、病例讨论与科研汇报', '专业严谨，可信'], pixel_retro: ['像素复古', '科技分享与游戏主题内容', '复古游戏，赛博极客'], psychology_attachment: ['心理疗愈', '心理治疗培训与咨询讲座', '专业温暖，治愈可信'], smart_red: ['活力橙红商务', '科技公司介绍与教育解决方案', '现代活力，几何感'], '中国电建_常规': ['中国电建（常规）', '工程建设与央企报告的稳健品牌模板', '专业稳健，央企气质'], '中国电建_现代': ['中国电建（现代）', '重大工程与国际业务展示', '宏大叙事，现代精密'], '中汽研_商务': ['中汽研（商务）', '认证展示与高端商务发布', '现代科技，权威专业'], '中汽研_常规': ['中汽研（常规）', '认证与检测场景', '专业权威，咨询感'], '中汽研_现代': ['中汽研（现代）', '前沿技术展示与新品发布', '未来科技，深沉精致'], '招商银行': ['招商银行', '高端金融机构报告与年报', '极简奢华，现代金融'], '科技蓝商务': ['科技蓝商务', '企业汇报与解决方案提案', '科技商务，专业干净'], '重庆大学': ['重庆大学', '学术答辩与科研汇报', '学术沉稳，现代极简'], consulting_classic: ['SIE 咨询', '酒红点缀、蓝灰结构线的咨询风', '专业克制，数据驱动'],
}

export function templateDisplay(template: TemplateRecord) {
  const mapped = templateLabels[template.id]
  return { label: mapped?.[0] || template.label || template.id, summary: mapped?.[1] || template.summary || '模板摘要暂不可用', tone: mapped?.[2] || template.tone || '' }
}
export const templateCategoryLabel = (category: TemplateCategory) => categoryLabels[category.id] || category.label || category.id
export const templateSceneLabel = (id: string) => sceneLabels[id] || id
