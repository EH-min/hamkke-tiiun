import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, Image, Modal, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { colors, fonts } from '@/config/theme';
import { usePhotoStatus } from '@/hooks/usePhotoUrls';
import { formatMonthDay } from '@/services/kst';
import type { ViewerPhoto } from '@/services/albumPhotos';

// 앨범 챕터의 사진을 전체 화면으로 옆으로 넘겨 본다. 열 때만 만들어져서 사진 주소도 그때 불러온다.
// 닫으면(✕, Android 뒤로 가기) 보던 책장 그대로 남는다.
// knownUrls: 책장이 이미 받은 사진 주소. 이 사진은 다시 조회하지 않고 첫 프레임부터 바로 띄운다.
export function AlbumPhotoViewer({ photos, startPath, knownUrls, onClose }: { photos: ViewerPhoto[]; startPath?: string; knownUrls?: Record<string, string>; onClose: () => void }) {
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const [start] = useState(() => Math.max(0, photos.findIndex((p) => p.path === startPath)));
  // 선택은 배열 번호가 아니라 사진 경로로 둔다. 기록이 나중에 도착해 목록이 바뀌어도 보던 사진이 그대로다.
  const [currentPath, setCurrentPath] = useState(startPath ?? photos[0]?.path);
  const index = Math.max(0, photos.findIndex((p) => p.path === currentPath));
  const listKey = photos.map((p) => p.path).join('|');
  const [broken, setBroken] = useState<Record<string, true>>({});
  const { urls, failed } = usePhotoStatus(photos.map((p) => p.path).filter((path) => !knownUrls?.[path])); // 이미 주소가 있는 사진은 다시 조회하지 않는다
  const listRef = useRef<FlatList<ViewerPhoto>>(null);
  const current = photos[index];
  // 목록이 바뀌면 보던 사진의 새 위치로 스크롤을 맞춘다. 빈 목록에서는 스크롤을 부르지 않는다(scrollToIndex가 예외를 던진다).
  const count = photos.length;
  useEffect(() => {
    if (count === 0) return;
    listRef.current?.scrollToIndex({ index, animated: false });
  }, [listKey, index, count]);
  // 열어 둔 사이 마지막 사진이 삭제되면(다른 기기 등) 뷰어를 닫고 같은 책장으로 돌아간다
  useEffect(() => {
    if (count === 0) onClose();
  }, [count, onClose]);
  if (count === 0) return null; // 닫히기 전 한 프레임에 "1 / 0"이 그려지지 않게 한다

  return (
    <Modal visible transparent animationType="fade" statusBarTranslucent onRequestClose={onClose}>
      <View style={styles.root} accessibilityViewIsModal>
        <FlatList
          ref={listRef}
          data={photos}
          horizontal
          pagingEnabled
          showsHorizontalScrollIndicator={false}
          keyExtractor={(p) => p.path}
          initialScrollIndex={start}
          getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })}
          onMomentumScrollEnd={(e) => {
            const next = photos[Math.min(photos.length - 1, Math.max(0, Math.round(e.nativeEvent.contentOffset.x / width)))];
            if (next) setCurrentPath(next.path);
          }}
          renderItem={({ item, index: i }) => {
            const url = knownUrls?.[item.path] ?? urls[item.path];
            const bad = (!knownUrls?.[item.path] && failed[item.path]) || broken[item.path];
            return (
              <View style={[styles.page, { width }]} accessibilityLabel={`사진 ${i + 1} / ${photos.length}`}>
                {bad ? (
                  <Text style={styles.fail}>사진을 불러오지 못했어요</Text>
                ) : url ? (
                  <Image source={{ uri: url }} fadeDuration={0} resizeMode="contain" onError={() => setBroken((b) => ({ ...b, [item.path]: true }))} style={styles.image} accessibilityIgnoresInvertColors />
                ) : (
                  <ActivityIndicator color="#ffffff" />
                )}
              </View>
            );
          }}
        />
        <View pointerEvents="box-none" style={[styles.top, { paddingTop: insets.top + 8 }]}>
          <Text style={styles.count}>{`${index + 1} / ${photos.length}`}</Text>
          <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="닫기" hitSlop={8} style={styles.close}>
            <View style={[styles.bar, { transform: [{ rotate: '45deg' }] }]} />
            <View style={[styles.bar, { transform: [{ rotate: '-45deg' }] }]} />
          </Pressable>
        </View>
        {!!current?.date && (
          <View pointerEvents="none" style={[styles.bottom, { paddingBottom: insets.bottom + 20 }]}>
            <Text style={styles.date}>{formatMonthDay(current.date)}</Text>
          </View>
        )}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#0e1411' },
  page: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
  fail: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 22, color: colors.line },
  top: { position: 'absolute', left: 0, right: 0, top: 0, paddingHorizontal: 20, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  count: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: '#ffffff' },
  close: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  bar: { position: 'absolute', width: 22, height: 2, borderRadius: 1, backgroundColor: '#ffffff' },
  bottom: { position: 'absolute', left: 0, right: 0, bottom: 0, alignItems: 'center' },
  date: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: '#ffffff' },
});
