import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { colors, type } from '@/config/theme';
import { CaptureTabButton } from './CaptureTabButton';
import { Icon } from './Icon';
import type { IconName } from './iconXml';

// Figma 하단 네비게이션/바: 홈 · 달력 · (촬영) · 앨범 · 마이. 시스템 인셋은 여기서 더한다.
export type NavTab = 'home' | 'calendar' | 'album' | 'my';

const TABS: Record<NavTab, { label: string; icon: 'home' | 'calendar' | 'album' | 'my' }> = {
  home: { label: '홈', icon: 'home' },
  calendar: { label: '달력', icon: 'calendar' },
  album: { label: '앨범', icon: 'album' },
  my: { label: '마이', icon: 'my' },
};

function TabItem({ tab, selected, onPress }: { tab: NavTab; selected: boolean; onPress: () => void }) {
  const { label, icon } = TABS[tab];
  const name = `${icon}-${selected ? 'fill' : 'line'}` as IconName;
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="tab"
      accessibilityLabel={label}
      accessibilityState={{ selected }}
      style={styles.item}
    >
      <Icon name={name} />
      <Text style={[selected ? type.navLabelBold : type.navLabel, { color: selected ? colors.brandPrimary : colors.textSub }]}>
        {label}
      </Text>
    </Pressable>
  );
}

type Props = {
  selected: NavTab;
  onSelect: (tab: NavTab) => void;
  onCapture: () => void;
};

export function BottomNav({ selected, onSelect, onCapture }: Props) {
  const { bottom } = useSafeAreaInsets();
  const item = (tab: NavTab) => <TabItem tab={tab} selected={selected === tab} onPress={() => onSelect(tab)} />;

  return (
    // 위쪽 30px은 촬영 원이 화면 위로 겹치는 자리라, 바를 그만큼 끌어올린다.
    <View style={{ paddingBottom: bottom, marginTop: -30 }}>
      <View style={styles.barBackground} />
      <View style={styles.row}>
        {item('home')}
        {item('calendar')}
        <CaptureTabButton onPress={onCapture} />
        {item('album')}
        {item('my')}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  // 바 배경은 촬영 원 아래쪽 30px 지점부터 시작하고, 맨 위에 1px 구분선이 있다.
  barBackground: {
    position: 'absolute',
    top: 30,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: colors.raised,
    borderTopWidth: 1,
    borderTopColor: colors.line,
  },
  row: { flexDirection: 'row', minHeight: 96 },
  item: { flex: 1, minHeight: 96, paddingTop: 42, alignItems: 'center', gap: 6 },
});
