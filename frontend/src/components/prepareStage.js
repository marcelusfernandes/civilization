export const prepareStageCatalog = {
  reading: 'progress.readingGraphEntities',
  generating_profiles: 'progress.generatingProfiles',
  generating_config: 'progress.generatingSimConfig',
  copying_scripts: 'progress.preparingScripts'
}

// Old preparation tasks may carry only the display label in their saved status message.
const legacyStageIds = new Map([
  ['生成Agent人设', 'generating_profiles'],
  ['生成模拟配置', 'generating_config'],
  ['准备模拟脚本', 'copying_scripts']
])

export const resolvePrepareStage = (value, translate) => {
  if (Object.hasOwn(prepareStageCatalog, value)) return value

  return legacyStageIds.get(value)
    ?? Object.keys(prepareStageCatalog).find(id => translate(prepareStageCatalog[id]) === value)
}
