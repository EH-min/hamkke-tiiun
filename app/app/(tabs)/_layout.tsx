import { Tabs, useRouter } from 'expo-router';
import { BottomNav, type NavTab } from '@/components/BottomNav';

// 하단 탭은 홈 · 달력 · (촬영 버튼) · 앨범 · 마이 (06-app.md, Figma 하단 네비게이션).
// TODO(docs): 마이(S12) 화면을 만들면 같은 이름의 라우트가 생기고 그때부터 이동된다.
// 가운데 촬영 버튼은 머무는 탭이 아니라 capture(S6)를 모달로 연다 (06-app.md).
const ROUTE_OF: Record<NavTab, string> = { home: 'index', calendar: 'calendar', album: 'album', my: 'my' };

export default function TabsLayout() {
  const router = useRouter();
  return (
    <Tabs
      screenOptions={{ headerShown: false }}
      tabBar={({ state, navigateToTab }) => {
        const current = state.routes[state.index].name;
        const selected = (Object.keys(ROUTE_OF) as NavTab[]).find((tab) => ROUTE_OF[tab] === current) ?? 'home';
        return (
          <BottomNav
            selected={selected}
            onSelect={(tab) => {
              const route = state.routes.find((r) => r.name === ROUTE_OF[tab]);
              if (route) navigateToTab(route.key);
            }}
            onCapture={() => router.push('/capture')}
          />
        );
      }}
    >
      <Tabs.Screen name="index" options={{ title: '홈' }} />
      <Tabs.Screen name="calendar" options={{ title: '달력' }} />
      <Tabs.Screen name="album" options={{ title: '앨범' }} />
    </Tabs>
  );
}
