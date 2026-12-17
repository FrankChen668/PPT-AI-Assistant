const blockerMessages: Record<string, string> = {
  'text-outside-canvas': '存在文字超出画布边界',
  'failed-slides': '仍有未生成成功的页面',
  'missing-slides': '缺少幻灯片页面',
  'outline-not-confirmed': '大纲尚未确认',
  'project-has-no-pages': '尚未添加幻灯片页面',
  'project-has-no-real-svg': '仍有页面缺少可交付内容',
  'real-generation-required': '需要完成页面生成',
  'placeholder-slides': '仍有占位页面',
  'blocked-slides': '仍有页面处于阻塞状态',
  'not-attempted-slides': '仍有页面尚未尝试生成',
  'export-failed': 'PPTX 导出失败',
  'export-stale': '已有 PPTX 已过期，请重新生成',
  'invalid-pptx': 'PPTX 文件无效',
  'page-count-mismatch': '页面数量与计划不一致',
  'missing-pptx': '缺少可下载的 PPTX 文件',
  'project-missing': '项目文件缺失',
}

export function formatDeliveryBlockers(codes: readonly string[]) {
  return codes.map((code) => blockerMessages[code] || code.replace(/[-_]+/g, ' ').trim()).join('；')
}
