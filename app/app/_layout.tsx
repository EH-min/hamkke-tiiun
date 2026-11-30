import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';

// TODO(docs): 로그인·동의·프로필·재배 여부에 따른 첫 화면 분기는 02-ux.md "앱을 켤 때 첫 화면" 표대로
// 로그인(Firebase) 연결 뒤에 추가한다. 지금은 홈(S4)만 연다.
export default function RootLayout() {
  return (
    <>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Screen name="(tabs)" />
      </Stack>
    </>
  );
}
