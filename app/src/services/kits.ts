import type { ImageSourcePropType } from 'react-native';
import templates from '../config/roadmapTemplates.json';
import type { PlantType } from '@/types/enums';

// 씨앗 키트 목록은 roadmapTemplates.json의 kits가 정본이다 (05-agent.md, 서버 config/roadmap_templates.json과 같은 내용).
export interface Kit {
  kit_id: string;
  crop_id: string;
  plant_name: string;
  plant_type: PlantType;
  expected_days: number | null; // LG 상품 페이지 성장기간(평균) 주 × 7
  germination_rate: number | null; // LG 상품 페이지 발아율 %
  spec_source_url: string | null;
  thinning_required: boolean | null;
  support_required: boolean | null;
}

export const KITS = templates.kits as unknown as Kit[];

// TODO(docs): 종류 이름은 문서에 '엽채류'만 나온다. 나머지는 01-decisions.md "엽채·허브·화훼"를 따랐고 열매채소는 임시다.
const PLANT_TYPE_LABEL: Record<PlantType, string> = {
  leafy: '엽채류',
  herb: '허브',
  flower: '화훼',
  fruiting: '열매채소',
};
export const plantTypeLabel = (type: PlantType) => PLANT_TYPE_LABEL[type];

// 키트 사진 (Figma "씨앗 키트 이미지" 사진형). 키트 17종 모두 있다.
const KIT_IMAGES: Record<string, ImageSourcePropType> = {
  cheongchima_lettuce: require('../../assets/images/kits/cheongchima_lettuce.jpg'),
  vitamin_greens: require('../../assets/images/kits/vitamin_greens.jpg'),
  dill: require('../../assets/images/kits/dill.jpg'),
  kale: require('../../assets/images/kits/kale.jpg'),
  romaine: require('../../assets/images/kits/romaine.jpg'),
  perilla: require('../../assets/images/kits/perilla.jpg'),
  butterhead_lettuce: require('../../assets/images/kits/butterhead_lettuce.jpg'),
  marigold_orange: require('../../assets/images/kits/marigold_orange.jpg'),
  marigold_yellow: require('../../assets/images/kits/marigold_yellow.jpg'),
  gazania_red: require('../../assets/images/kits/gazania_red.jpg'),
  snapdragon_pink: require('../../assets/images/kits/snapdragon_pink.jpg'),
  impatiens_white: require('../../assets/images/kits/impatiens_white.jpg'),
  osteospermum_white: require('../../assets/images/kits/osteospermum_white.jpg'),
  french_marigold_mix: require('../../assets/images/kits/french_marigold_mix.jpg'),
  cherry_tomato: require('../../assets/images/kits/cherry_tomato.jpg'),
  yellow_cherry_tomato: require('../../assets/images/kits/yellow_cherry_tomato.jpg'),
  sunflower: require('../../assets/images/kits/sunflower.jpg'),
};
export const kitImage = (kitId: string): ImageSourcePropType | null => KIT_IMAGES[kitId] ?? null;

// 재배 시작 카드의 이름과 색: "메리골드(주황색)" → 이름 "메리골드", 색 "주황색". 괄호가 없으면 색은 비운다.
export function kitLabel(kit: Kit): { name: string; detail: string } {
  const m = /^(.*?)\((.+)\)$/.exec(kit.plant_name);
  return m ? { name: m[1], detail: m[2] } : { name: kit.plant_name, detail: '' };
}

// 재배 시작 화면의 묶음 (Figma 칩: 전체 · 잎채소·허브 · 꽃 · 열매).
// TODO(docs): 묶음 이름은 Figma 칩 문구다. 02-ux.md S3에는 아직 없다.
export type KitGroup = 'leafy_herb' | 'flower' | 'fruiting';
export const KIT_GROUPS: { key: KitGroup; label: string; title: string; types: PlantType[] }[] = [
  { key: 'leafy_herb', label: '잎채소·허브', title: '잎채소·허브', types: ['leafy', 'herb'] },
  { key: 'flower', label: '꽃', title: '꽃', types: ['flower'] },
  { key: 'fruiting', label: '열매', title: '열매', types: ['fruiting'] },
];
