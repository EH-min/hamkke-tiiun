import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { AuthProvider, useAuth } from '@/hooks/useAuth';
import { fonts } from '@/config/theme';

SplashScreen.preventAutoHideAsync().catch(() => {});

// 02-ux.md "앱을 켤 때 첫 화면": 로그인 안 됨 → S1.
// TODO(docs): consent_at / child_name / 재배 여부에 따른 S1-1·S2·S3 분기는 users 문서 구독(useUser)을 붙일 때 추가한다.
function RootStack() {
  const { loading, user } = useAuth();
  const [fontsLoaded, fontError] = useFonts({
    [fonts.regular]: require('../assets/fonts/Pretendard-Regular.otf'),
    [fonts.medium]: require('../assets/fonts/Pretendard-Medium.otf'),
    [fonts.semibold]: require('../assets/fonts/Pretendard-SemiBold.otf'),
    [fonts.bold]: require('../assets/fonts/Pretendard-Bold.otf'),
  });
  // 폰트를 못 불러와도 앱은 열린다(시스템 글꼴).
  const ready = !loading && (fontsLoaded || !!fontError);

  useEffect(() => {
    if (ready) SplashScreen.hideAsync().catch(() => {});
  }, [ready]);

  // 저장된 로그인 세션과 폰트를 확인하는 동안은 스플래시를 유지한다.
  if (!ready) return null;

  return (
    <Stack screenOptions={{ headerShown: false }}>
      <Stack.Protected guard={!!user}>
        <Stack.Screen name="(tabs)" />
      </Stack.Protected>
      <Stack.Protected guard={!user}>
        <Stack.Screen name="(onboarding)/login" />
      </Stack.Protected>
    </Stack>
  );
}

export default function RootLayout() {
  return (
    <AuthProvider>
      <StatusBar style="dark" />
      <RootStack />
    </AuthProvider>
  );
}
