import { useEffect, useState } from 'react';
import { Image, Linking, Pressable, StyleSheet, Text, View } from 'react-native';
import { SvgXml } from 'react-native-svg';
import { colors, fonts } from '@/config/theme';
import { MANAGEMENT_LABEL, managementMethod } from '@/services/cultivation';
import type { ManagementGuideMethod, ManagementScheduleItem } from '@/types/cultivation';
import { iconXml } from './iconXml';

// 로드맵 현재 단계 카드 안의 관리 안내(솎아주기·지지대) 접이식 한 줄 (Figma S5 · PR #57).
// 접힌 채로 시작하고, 펼치면 그림(있을 때) · 작업 순서 · 안내 원문 링크가 보인다. 줄마다 따로 접고 편다.
// 그림은 image_url이 있고 불러올 수 있을 때만 보이고, 못 불러오면 그 자리 없이 순서부터 이어진다.
const isHttps = (url?: string): url is string => !!url && /^https:\/\//i.test(url);

function sourceLabel(url: string): string {
  const host = url.replace(/^https:\/\//i, '').split('/')[0].toLowerCase();
  return host.endsWith('lge.co.kr') ? 'LG 공식 가이드 보기 ↗' : '안내 원문 보기 ↗';
}

export function ManagementGuide({ item }: { item: ManagementScheduleItem }) {
  const [open, setOpen] = useState(false);
  const [imageFailed, setImageFailed] = useState(false);
  const method = managementMethod(item);
  const label = MANAGEMENT_LABEL[item.management_type] ?? item.title;
  const imageUrl = isHttps(method?.image_url) ? method?.image_url : undefined;

  // 펼쳤을 때 바로 보이도록 그림을 미리 받아 둔다(실패해도 상관없다)
  useEffect(() => {
    if (imageUrl) Image.prefetch(imageUrl).catch(() => {});
  }, [imageUrl]);

  // 작업 방법이 없는 항목(옛 재배이고 공통 템플릿에도 없을 때)은 펼칠 수 없는 한 줄로만 보여 준다
  if (!method) {
    return (
      <View style={[styles.box, { backgroundColor: colors.surface }]}>
        <View style={styles.header}>
          <Text style={[styles.title, { color: colors.text }]}>{label}</Text>
        </View>
      </View>
    );
  }

  // 펼칠 때마다 그림 실패 표시를 지워 다시 시도한다(연결이 돌아온 뒤에도 같은 화면에서 그림이 다시 나오게)
  const toggle = () => {
    if (!open) setImageFailed(false);
    setOpen((v) => !v);
  };

  return (
    <View style={[styles.box, { backgroundColor: open ? colors.raised : colors.surface }]}>
      <Pressable onPress={toggle} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ expanded: open }} style={styles.header}>
        <Text style={[styles.title, { color: open ? colors.green800 : colors.text }]}>{label}</Text>
        <SvgXml xml={iconXml[open ? 'fold' : 'unfold']} width={13.65} height={7.65} />
      </Pressable>
      {open && <MethodBody method={method} imageFailed={imageFailed} onImageError={() => setImageFailed(true)} />}
    </View>
  );
}

/** 작업 방법 본문: 그림(있을 때) · 작업 순서 · 안내 원문 링크. 로드맵 관리 안내와 홈 [방법 보기] 시트가 같이 쓴다. */
export function MethodBody({ method, imageFailed, onImageError }: { method: ManagementGuideMethod; imageFailed?: boolean; onImageError?: () => void }) {
  const imageUrl = isHttps(method.image_url) ? method.image_url : undefined;
  const sourceUrl = isHttps(method.source_url) ? method.source_url : undefined;
  const openSource = async () => {
    if (!sourceUrl) return;
    try {
      await Linking.openURL(sourceUrl);
    } catch {
      // 브라우저를 열지 못해도 앱은 그대로 둔다
    }
  };
  return (
    <View style={styles.body}>
      {imageUrl && !imageFailed ? (
        <View style={styles.imageBox}>
          <Image source={{ uri: imageUrl }} resizeMode="contain" onError={onImageError} accessible accessibilityRole="image" accessibilityLabel={method.image_alt} style={styles.image} />
        </View>
      ) : null}
      <View style={styles.steps}>
        {method.steps.map((text, i) => (
          <View key={i} style={styles.step}>
            <View style={styles.num}>
              <Text style={styles.numText}>{i + 1}</Text>
            </View>
            <Text style={styles.stepText}>{text}</Text>
          </View>
        ))}
      </View>
      {sourceUrl ? (
        <Pressable onPress={openSource} accessibilityRole="link" accessibilityLabel={sourceLabel(sourceUrl).replace(' ↗', '')} style={styles.link}>
          <Text style={styles.linkText}>{sourceLabel(sourceUrl)}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderRadius: 10, borderWidth: 1, borderColor: colors.line, overflow: 'hidden' },
  // 머리글은 테두리 위까지 덮는다(시안: left -1, top -1, 폭 232)
  header: { height: 48, marginTop: -1, marginHorizontal: -1, paddingLeft: 12, paddingRight: 18, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', backgroundColor: colors.surface },
  title: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 20 },
  body: { paddingHorizontal: 11, paddingTop: 11, paddingBottom: 3 },
  imageBox: { marginTop: 1, marginBottom: 13, height: 154, borderRadius: 7, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.raised, alignItems: 'center', justifyContent: 'center' },
  image: { width: 192, height: 144 },
  steps: { gap: 10 },
  step: { flexDirection: 'row' },
  num: { width: 20, height: 20, marginTop: 1, borderRadius: 10, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' },
  numText: { fontFamily: fonts.semibold, fontSize: 12, lineHeight: 16, color: colors.green800 },
  stepText: { flex: 1, marginLeft: 10, fontFamily: fonts.regular, fontSize: 14, lineHeight: 20, color: colors.text },
  link: { height: 44, marginTop: 13, paddingTop: 11, borderRadius: 5 },
  linkText: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 18, color: colors.green800 },
});
