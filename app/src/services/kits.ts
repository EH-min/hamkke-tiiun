import type { ImageSourcePropType } from 'react-native';
import templates from '../config/roadmapTemplates.json';
import type { PlantType } from '@/types/enums';

// 씨앗 키트 목록은 roadmapTemplates.json의 kits가 정본이다 (05-agent.md, 서버 config/roadmap_templates.json과 같은 내용).
export interface Kit {
  kit_id: string;
  crop_id: string;
  plant_name: string;
  plant_type: PlantType;
  expected_days: number | null;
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

// TODO(docs): Figma에는 청치마상추 사진만 있다. 나머지 키트 사진이 정해지면 여기에 추가한다.
const KIT_IMAGES: Record<string, ImageSourcePropType> = {
  cheongchima_lettuce: require('../../assets/images/kits/cheongchima_lettuce.jpg'),
};
export const kitImage = (kitId: string): ImageSourcePropType | null => KIT_IMAGES[kitId] ?? null;
