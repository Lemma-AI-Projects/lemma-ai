/** 原话太长时只留前面一段，后面加「…」。按字算，不按字节。 */
export function shortenRequest(text: string, maxLength = 30): string {
  const characters = Array.from(text.trim())
  if (characters.length <= maxLength) {
    return characters.join('')
  }
  return `${characters.slice(0, maxLength).join('')}…`
}
