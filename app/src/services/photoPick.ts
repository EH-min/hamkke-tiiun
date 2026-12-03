// 후보 경로 중 실제로 불러온 첫 사진. 앞선 후보가 아직 불러오는 중이면 기다리고(wait), 모두 못 불러왔으면 둘 다 없다.
// urls는 주소를 받은 경로, failed는 주소 조회나 이미지 열기에 실패한 경로다.
export function pickPhoto(candidates: (string | undefined)[], { urls, failed }: { urls: Record<string, string>; failed: Record<string, true> }): { uri?: string; path?: string; wait: boolean } {
  for (const p of candidates) {
    if (!p || failed[p]) continue;
    if (urls[p]) return { uri: urls[p], path: p, wait: false };
    return { wait: true };
  }
  return { wait: false };
}
