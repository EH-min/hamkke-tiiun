// Figma "틔운 관찰 일기 · Android 리디자인"의 변수(role/*, brand/*, status/*, gray/*) 값.
// 값은 Figma 기준이다. 바꿀 때는 Figma 변수와 함께 고친다.
export const colors = {
  bg: '#f9fbfa', // 화면 배경 (role/bg)
  primarySoft: '#f0f9f3',
  green700: '#1a7f35',
  green800: '#156029',
  brandPrimary: '#17803f',
  text: '#1d2520',
  textSub: '#657269',
  raised: '#ffffff',
  surface: '#f2f5f3',
  warm: '#faf9f5', // 오늘의 가이드 카드 바탕
  sunBg: '#fdf3de', // 안내 배너·살펴볼 점 (status/sun/bg)
  sunText: '#8a5a0a', // (status/sun/text)
  line: '#e6eae7',
  gray300: '#d3d9d5',
  gray500: '#87928a',
  gray700: '#4b584f',
  onPrimary: '#ffffff',
  primaryButtonFill: '#1a7f35',
  primaryButtonPressed: '#156029',
  primaryPressed: '#209d41', // 입력 포커스 테두리
  captureFill: '#209d41',
  capturePressed: '#1a7f35',
  captureShadow: 'rgba(40, 177, 76, 0.16)',
  deletePressOverlay: 'rgba(29, 37, 32, 0.14)',
  tomatoText: '#b83a24', // 삭제 버튼, 오류 문구
  tomatoDot: '#d9472f', // 오류 테두리
} as const;

// Pretendard. 안드로이드는 굵기별로 글꼴 이름을 따로 등록해야 해서 fontWeight 대신 fontFamily로 고른다.
// 파일은 assets/fonts에 있고 루트 레이아웃(useFonts)에서 불러온다.
export const fonts = {
  regular: 'Pretendard-Regular',
  medium: 'Pretendard-Medium',
  semibold: 'Pretendard-SemiBold',
  bold: 'Pretendard-Bold',
} as const;

// Figma 텍스트 스타일
export const type = {
  appBarTitle: { fontFamily: fonts.bold, fontSize: 24, lineHeight: 32 },
  buttonLabel: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 22 },
  fieldLabel: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20 },
  fieldValue: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 22 },
  fieldHelper: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19 },
  chipLabel: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20 },
  navLabel: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16 },
  navLabelBold: { fontFamily: fonts.bold, fontSize: 12, lineHeight: 16 },
} as const;
