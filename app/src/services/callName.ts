// 06-app.md "호칭": 마지막 글자가 한글이고 받침이 있으면 '이'를 붙인다 (하윤 → 하윤이).
export function toCallName(name: string): string {
  const c = name.trim().charCodeAt(name.trim().length - 1);
  const hasBatchim = c >= 0xac00 && c <= 0xd7a3 && (c - 0xac00) % 28 !== 0;
  return hasBatchim ? name.trim() + '이' : name.trim();
}
