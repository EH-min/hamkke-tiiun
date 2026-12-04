import { Tabs, useRouter } from 'expo-router';
import { BottomNav, type NavTab } from '@/components/BottomNav';
import { useAuth } from '@/hooks/useAuth';
import { usePushSync } from '@/hooks/usePushSync';
import { useUser } from '@/hooks/useUser';

// 하단 탭은 홈 · 달력 · (촬영 버튼) · 앨범 · 마이 (06-app.md, Figma 하단 네비게이션).
// 가운데 촬영 버튼은 머무는 탭이 아니라 capture(S6)를 모달로 연다 (06-app.md).
const ROUTE_OF: Record<NavTab, string> = { home: 'index', calendar: 'calendar', album: 'album', my: 'my' };

export default function TabsLayout() {
  const router = useRouter();
  const { user } = useAuth();
  const { user: profile } = useUser(user?.uid);
  usePushSync(user?.uid, profile);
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
      <Tabs.Screen name="my" options={{ title: '마이' }} />
    </Tabs>
  );
}
