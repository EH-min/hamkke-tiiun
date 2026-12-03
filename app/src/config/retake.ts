import type { RetakeReason } from '@/types/enums';

// 재촬영 이유별 제목과 팁 (02-ux.md). S7 시트와 S8 달력 행이 같이 쓴다.
// TODO(docs): TOO_DARK/TOO_BRIGHT 제목은 시안·문서에 한 곳으로 정해진 문구가 없어 임시로 둔다.
export const RETAKE: Record<RetakeReason, { title: string; tip: string }> = {
  BLURRY: { title: '사진이 흔들렸어요', tip: '두 손으로 잡고 찍어 주세요.' },
  TOO_DARK: { title: '사진이 너무 어두워요', tip: '조명이 켜진 곳에서 식물이 밝게 보이도록 다시 찍어 주세요.' },
  TOO_BRIGHT: { title: '사진이 너무 밝아요', tip: '빛이 직접 닿지 않는 곳에서 다시 찍어 주세요.' },
  IRRELEVANT: { title: '틔운이 잘 보이지 않아요', tip: '화분이 화면 가운데 오게 찍어 주세요.' },
  UNSAFE: { title: '이 사진은 쓸 수 없어요', tip: '다른 사진으로 다시 찍어 주세요.' },
};
