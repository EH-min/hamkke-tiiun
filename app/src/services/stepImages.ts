import type { ImageSourcePropType } from 'react-native';
import type { PlantType, RoadmapStep } from '@/types/enums';

// 단계 그림 (Figma "성장 로드맵 / 단계 그림"): 앞 네 단계는 모든 작물이 같고, 마지막 단계는 작물 종류별로 다르다 (02-ux.md S5).
// 잎채소·허브는 수확, 화훼는 꽃 피우기, 열매채소는 열매 수확 그림이다.
const COMMON: Record<Exclude<RoadmapStep, 'harvest'>, ImageSourcePropType> = {
  plant: require('../../assets/images/steps/plant.png'),
  wait: require('../../assets/images/steps/wait.png'),
  sprout: require('../../assets/images/steps/sprout.png'),
  leaf: require('../../assets/images/steps/leaf.png'),
};
const LAST: Record<PlantType, ImageSourcePropType> = {
  leafy: require('../../assets/images/steps/harvest_leafy.png'),
  herb: require('../../assets/images/steps/harvest_leafy.png'),
  flower: require('../../assets/images/steps/flower.png'),
  fruiting: require('../../assets/images/steps/fruit.png'),
};

export const stepImage = (step: RoadmapStep, plantType: PlantType): ImageSourcePropType => (step === 'harvest' ? LAST[plantType] : COMMON[step]);
