import { Tabs } from 'expo-router';

// TODO(docs): 하단 탭은 홈 · 달력 · (촬영 버튼) · 앨범 · 마이 (06-app.md).
// 달력·앨범·마이 화면과 가운데 촬영 버튼(CaptureTabButton)은 해당 화면을 만들 때 추가한다.
export default function TabsLayout() {
  return (
    <Tabs screenOptions={{ headerShown: false, tabBarActiveTintColor: '#2f7d4f' }}>
      <Tabs.Screen name="index" options={{ title: '홈', tabBarIcon: () => null }} />
    </Tabs>
  );
}
