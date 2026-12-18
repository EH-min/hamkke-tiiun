// 표지 -1, 본문 0..n-1, 비교 n. 시스템 뒤로 가기용 가장자리는 비워 둔다.
export function horizontalTurn(dx: number, dy: number, startX: number, width: number) {
  return startX >= 20 && startX <= width - 20 && Math.abs(dx) >= 10 && Math.abs(dx) > Math.abs(dy) * 1.5;
}

export function turnTarget(page: number, last: number, dx: number, vx: number, width: number) {
  const flick = Math.abs(dx) >= 24 && Math.sign(dx) * vx >= 0.5;
  if (!flick && Math.abs(dx) < width * 0.24) return page;
  return Math.max(-1, Math.min(last, page - Math.sign(dx)));
}
