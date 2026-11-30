import { Tabs } from 'expo-router';
import { BottomNav, type NavTab } from '@/components/BottomNav';

// 하단 탭은 홈 · 달력 · (촬영 버튼) · 앨범 · 마이 (06-app.md, Figma 하단 네비게이션).
// TODO(docs): 달력(S8)·앨범(S11)·마이(S12) 화면을 만들면 같은 이름의 라우트가 생기고 그때부터 이동된다.
// TODO(docs): 촬영 버튼은 capture(S6)를 모달로 연다. 화면이 생기면 onCapture를 연결한다.
const ROUTE_OF: Record<NavTab, string> = { home: 'index', calendar: 'calendar', album: 'album', my: 'my' };

export default function TabsLayout() {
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
            onCapture={() => {}}
          />
        );
      }}
    >
      <Tabs.Screen name="index" options={{ title: '홈' }} />
    </Tabs>
  );
}
