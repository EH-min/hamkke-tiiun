import { useFonts } from 'expo-font';
import { Stack } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect, useState } from 'react';
import { AuthProvider, useAuth } from '@/hooks/useAuth';
import { usePastCultivations } from '@/hooks/useCultivation';
import { RefreshUserContext, useUser } from '@/hooks/useUser';
import { fonts } from '@/config/theme';

SplashScreen.preventAutoHideAsync().catch(() => {});

// 02-ux.md "앱을 켤 때 첫 화면": 로그인 안 됨 → S1, consent_at 없음 → S1-1, child_name 없음 → S2, 진행 중 재배 없음 → S3.
// 진행 중 재배가 없어도 지난 재배(status=done)가 있으면 홈([새 재배 시작])으로 간다. 둘 다 없을 때만 S3이다.
function RootStack() {
  const { loading, user } = useAuth();
  const { loading: profileLoading, user: profile, refresh } = useUser(user?.uid);
  const [fontsLoaded, fontError] = useFonts({
    [fonts.regular]: require('../assets/fonts/Pretendard-Regular.otf'),
    [fonts.medium]: require('../assets/fonts/Pretendard-Medium.otf'),
    [fonts.semibold]: require('../assets/fonts/Pretendard-SemiBold.otf'),
    [fonts.bold]: require('../assets/fonts/Pretendard-Bold.otf'),
  });
  const [started, setStarted] = useState(false);
  const { loading: pastLoading, past } = usePastCultivations(
    user?.uid,
    !!profile?.consent_at && !!profile?.child_name && !profile?.active_cultivation_id,
  );
  // 폰트를 못 불러와도 앱은 열린다(시스템 글꼴).
  const ready = !loading && !profileLoading && !pastLoading && (fontsLoaded || !!fontError);

  useEffect(() => {
    if (ready) SplashScreen.hideAsync().catch(() => {});
  }, [ready]);

  // 저장된 로그인 세션, 동의 여부, 폰트를 확인하는 동안은 스플래시를 유지한다.
  // 한 번 열린 뒤에는 닫지 않는다: 수확하면 진행 중 재배가 사라져 지난 재배를 다시 읽는데, 그 동안 화면(S10)이 내려가면 안 된다.
  if (ready && !started) setStarted(true);
  if (!ready && !started) return null;

  const consented = !!profile?.consent_at;
  const hasProfile = !!profile?.child_name;
  const hasCultivation = !!profile?.active_cultivation_id;
  const hasPast = past.length > 0;

  return (
    <RefreshUserContext.Provider value={refresh}>
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Protected guard={!!user && consented && hasProfile && (hasCultivation || hasPast || pastLoading)}>
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="record/[id]" />
          <Stack.Screen name="record/detail/[id]" />
          <Stack.Screen name="roadmap" />
          <Stack.Screen name="harvest" />
          <Stack.Screen name="then-now" />
          <Stack.Screen name="profile-edit" />
          <Stack.Screen name="policy" />
          <Stack.Screen name="album/[cid]" />
          <Stack.Screen name="past/[cid]" />
          <Stack.Screen name="kit-recommendation" />
          <Stack.Screen name="capture" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom', gestureEnabled: false }} />
        </Stack.Protected>
        <Stack.Protected guard={!!user && consented && hasProfile && !hasCultivation && !pastLoading}>
          <Stack.Screen name="(onboarding)/start" />
        </Stack.Protected>
        <Stack.Protected guard={!!user && consented && !hasProfile}>
          <Stack.Screen name="(onboarding)/profile" />
        </Stack.Protected>
        <Stack.Protected guard={!!user && !consented}>
          <Stack.Screen name="(onboarding)/consent" />
          <Stack.Screen name="(onboarding)/privacy" />
        </Stack.Protected>
        <Stack.Protected guard={!user}>
          <Stack.Screen name="(onboarding)/login" />
        </Stack.Protected>
      </Stack>
    </RefreshUserContext.Provider>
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
