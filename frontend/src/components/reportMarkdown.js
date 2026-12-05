const htmlEntities = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
}

export function escapeMarkdownSource(text) {
  return text.replace(/[&<>"']/g, character => htmlEntities[character])
}
