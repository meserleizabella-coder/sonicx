import json
import random
import sys
from enum import Enum, auto
from pathlib import Path

import pygame

# Пути (строго относительные)
BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
IMAGES_DIR = ASSETS_DIR / "images"
HIGHSCORE_FILE = BASE_DIR / "highscore.json"

# Экран и FPS
SCREEN_WIDTH = 960
SCREEN_HEIGHT = 540
FPS = 60
TITLE = "Sonic 2D: Green Hill Zone"

# Цвета (RGB)
SKY_BLUE = (48, 176, 224)
GROUND_BROWN = (139, 69, 19)
GRASS_GREEN = (34, 177, 76)
SONIC_BLUE = (0, 85, 255)
SONIC_SPIN_BLUE = (0, 45, 180)
RING_GOLD = (255, 215, 0)
ENEMY_RED = (220, 40, 40)
WHITE = (255, 255, 255)
OVERLAY_DARK = (0, 0, 0, 160)

# Физика игрока и мира
PLAYER_ACCEL = 0.75
PLAYER_FRICTION = 0.86
PLAYER_MAX_SPEED = 10.5
PLAYER_JUMP_FORCE = -20.0
GRAVITY = 0.75
GROUND_Y = SCREEN_HEIGHT - 84
LEVEL_WIDTH = 6400  # Длина уровня в пикселях

# Баланс игры
START_LIVES = 3
RING_SCORE = 10
ENEMY_SCORE = 100
INVULNERABILITY_MS = 1500


def load_pixel_sprite(
    filename: str,
    target_height: int,
    remove_white_bg: bool = True,
    crop_empty: bool = True,
    fallback_color: tuple[int, int, int] = SONIC_BLUE,
    fallback_size: tuple[int, int] = (44, 52),
) -> pygame.Surface:
    """Загружает спрайт и убирает белый фон только снаружи, сохраняя белые глаза."""
    path = IMAGES_DIR / filename
    if not path.exists():
        surf = pygame.Surface(fallback_size, pygame.SRCALPHA)
        surf.fill(fallback_color)
        return surf

    raw = pygame.image.load(str(path)).convert_alpha()
    width, height = raw.get_size()

    if remove_white_bg:
        cleaned = raw.copy()
        visited = set()
        queue = []

        def is_bg_pixel(px: int, py: int) -> bool:
            r, g, b, a = cleaned.get_at((px, py))
            return a == 0 or (r > 235 and g > 235 and b > 235)

        # Начинаем поиск фона только с самых краёв картинки
        for x in range(width):
            for y in (0, height - 1):
                if (x, y) not in visited and is_bg_pixel(x, y):
                    visited.add((x, y))
                    queue.append((x, y))
        for y in range(height):
            for x in (0, width - 1):
                if (x, y) not in visited and is_bg_pixel(x, y):
                    visited.add((x, y))
                    queue.append((x, y))

        # Стираем только тот белый цвет, который соединён с краями
        while queue:
            cx, cy = queue.pop()
            cleaned.set_at((cx, cy), (0, 0, 0, 0))
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if 0 <= nx < width and 0 <= ny < height and (nx, ny) not in visited:
                    if is_bg_pixel(nx, ny):
                        visited.add((nx, ny))
                        queue.append((nx, ny))

        raw = cleaned

    if filename in ("sonic_idle.png", "sonic_run.png"):
        bbox_temp = raw.get_bounding_rect(min_alpha=10)
        if bbox_temp.width > 0:
            # Ищем зелёный пиксель радужки в передней половине головы
            eye_x_start = bbox_temp.left + int(bbox_temp.width * 0.55)
            eye_x_end = bbox_temp.right
            eye_y_start = bbox_temp.top + int(bbox_temp.height * 0.20)
            eye_y_end = bbox_temp.top + int(bbox_temp.height * 0.60)

            green_pixels = []
            for y in range(eye_y_start, eye_y_end):
                for x in range(eye_x_start, eye_x_end):
                    r, g, b, a = raw.get_at((x, y))
                    # Находим зелёную радужку (зелёный канал заметно выше красного и синего)
                    if a > 200 and g > r + 25 and g > b + 20:
                        green_pixels.append((x, y))

            if green_pixels:
                min_gx = min(p[0] for p in green_pixels)
                max_gx = max(p[0] for p in green_pixels)
                min_gy = min(p[1] for p in green_pixels)
                eye_w = max_gx - min_gx + 1

                # Закрашиваем прозрачные пиксели белым ровно над зелёной радужкой на высоту одного пиксельного блока
                for py in range(max(0, min_gy - eye_w), min_gy):
                    for px in range(min_gx, max_gx + 1):
                        if raw.get_at((px, py))[3] < 200:
                            raw.set_at((px, py), (255, 255, 255, 255))
    
    if crop_empty:
        bbox = raw.get_bounding_rect(min_alpha=10)
        if bbox.width > 0 and bbox.height > 0:
            raw = raw.subsurface(bbox).copy()

    scale_ratio = target_height / max(1, raw.get_height())
    new_width = max(1, int(raw.get_width() * scale_ratio))
    return pygame.transform.scale(raw, (new_width, target_height))


class Platform(pygame.sprite.Sprite):
    """Платформа из вашей текстуры земли, на которую можно запрыгивать сверху."""

    def __init__(self, x: int, y: int, width: int, tile_surf: pygame.Surface) -> None:
        super().__init__()
        height = tile_surf.get_height()
        self.image = pygame.Surface((width, height), pygame.SRCALPHA)
        tile_w = tile_surf.get_width()

        for offset_x in range(0, width, tile_w):
            self.image.blit(tile_surf, (offset_x, 0))

        self.rect = self.image.get_rect(topleft=(x, y))


class Player(pygame.sprite.Sprite):
    """Соник со спрайтовой анимацией, разворотом и прыжком по платформам."""

    def __init__(self, x: int, y: int) -> None:
        super().__init__()
        # Загружаем ваши 3 кадра
        self.idle_right = load_pixel_sprite("sonic_idle.png", target_height=56)
        self.run_right = load_pixel_sprite("sonic_run.png", target_height=54)
        self.jump_base = load_pixel_sprite("sonic_jump.png", target_height=46)

        self.idle_left = pygame.transform.flip(self.idle_right, True, False)
        self.run_left = pygame.transform.flip(self.run_right, True, False)

        self.image = self.idle_right
        self.rect = self.image.get_rect(midbottom=(x, y))

        self.vel_x = 0.0
        self.vel_y = 0.0
        self.on_ground = False
        self.is_spinning = False
        self.facing_right = True

        self.anim_timer = 0.0
        self.anim_frame = 0
        self.spin_angle = 0

        self.rings = 0
        self.lives = START_LIVES
        self.invulnerable_until = 0

    def handle_input(self) -> None:
        keys = pygame.key.get_pressed()
        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            self.vel_x -= PLAYER_ACCEL
            self.facing_right = False
        if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            self.vel_x += PLAYER_ACCEL
            self.facing_right = True

        if (keys[pygame.K_SPACE] or keys[pygame.K_UP] or keys[pygame.K_w]) and self.on_ground:
            self.vel_y = PLAYER_JUMP_FORCE
            self.on_ground = False
            self.is_spinning = True

    def apply_physics(self, platforms: pygame.sprite.Group) -> None:
        # Горизонтальное движение
        self.vel_x *= PLAYER_FRICTION
        if abs(self.vel_x) < 0.15:
            self.vel_x = 0.0
        self.vel_x = max(-PLAYER_MAX_SPEED, min(PLAYER_MAX_SPEED, self.vel_x))
        self.rect.x += int(self.vel_x)

        # Границы уровня
        if self.rect.left < 0:
            self.rect.left = 0
            self.vel_x = 0.0
        if self.rect.right > LEVEL_WIDTH:
            self.rect.right = LEVEL_WIDTH
            self.vel_x = 0.0

        # Вертикальное движение и проверка платформ
        prev_bottom = self.rect.bottom
        self.vel_y += GRAVITY
        self.rect.y += int(self.vel_y)
        self.on_ground = False

        # Приземление на подвесные платформы (только при падении сверху)
        if self.vel_y >= 0:
            for plat in platforms:
                if self.rect.colliderect(plat.rect) and prev_bottom <= plat.rect.top + 14:
                    self.rect.bottom = plat.rect.top
                    self.vel_y = 0.0
                    self.on_ground = True
                    self.is_spinning = False
                    break

        # Основной пол уровня
        if self.rect.bottom >= GROUND_Y:
            self.rect.bottom = GROUND_Y
            self.vel_y = 0.0
            self.on_ground = True
            self.is_spinning = False

    def update_visuals(self) -> None:
        bottom = self.rect.bottom
        centerx = self.rect.centerx

        if self.is_spinning:
            # Вращение клубка в прыжке
            direction = -1 if self.facing_right else 1
            self.spin_angle = (self.spin_angle + 22 * direction) % 360
            self.image = pygame.transform.rotate(self.jump_base, self.spin_angle)
            self.rect = self.image.get_rect(center=(centerx, bottom - 23))
        else:
            self.spin_angle = 0
            if abs(self.vel_x) > 0.6:
                # Чередование кадров стойки и бега (темп зависит от скорости)
                self.anim_timer += abs(self.vel_x) * 0.045
                if self.anim_timer >= 1.0:
                    self.anim_timer = 0.0
                    self.anim_frame = 1 - self.anim_frame

                if self.anim_frame == 0:
                    self.image = self.run_right if self.facing_right else self.run_left
                else:
                    self.image = self.idle_right if self.facing_right else self.idle_left
            else:
                self.anim_frame = 0
                self.image = self.idle_right if self.facing_right else self.idle_left

            self.rect = self.image.get_rect(midbottom=(centerx, bottom))

        # Мигание при неуязвимости
        now = pygame.time.get_ticks()
        if now < self.invulnerable_until and (now // 100) % 2 == 0:
            self.image.set_alpha(90)
        else:
            self.image.set_alpha(255)

    def take_damage(self) -> bool:
        now = pygame.time.get_ticks()
        if now < self.invulnerable_until:
            return False

        self.invulnerable_until = now + INVULNERABILITY_MS
        self.vel_y = PLAYER_JUMP_FORCE * 0.6

        if self.rings > 0:
            self.rings = 0
            return False

        self.lives -= 1
        return self.lives <= 0

    def update(self, platforms: pygame.sprite.Group) -> None:
        self.handle_input()
        self.apply_physics(platforms)
        self.update_visuals()


class Enemy(pygame.sprite.Sprite):
    """Бадник (Мотобаг), патрулирующий участок земли или платформы."""

    def __init__(self, x: int, y: int, patrol_dist: int = 160, speed: float = 2.5) -> None:
        super().__init__()
        self.img_left = load_pixel_sprite(
            "enemy.png", target_height=42, fallback_color=ENEMY_RED, fallback_size=(46, 36)
        )
        self.img_right = pygame.transform.flip(self.img_left, True, False)

        self.image = self.img_left
        self.rect = self.image.get_rect(midbottom=(x, y))
        self.start_x = x
        self.patrol_dist = patrol_dist
        self.speed = -abs(speed)

    def update(self) -> None:
        self.rect.x += int(self.speed)
        if self.rect.centerx < self.start_x - self.patrol_dist:
            self.speed = abs(self.speed)
            self.image = self.img_right
        elif self.rect.centerx > self.start_x + self.patrol_dist:
            self.speed = -abs(self.speed)
            self.image = self.img_left


class Ring(pygame.sprite.Sprite):
    """Золотое кольцо для сбора очков и защиты от урона."""

    def __init__(self, x: int, y: int) -> None:
        super().__init__()
        self.image = pygame.Surface((28, 28), pygame.SRCALPHA)
        pygame.draw.circle(self.image, RING_GOLD, (14, 14), 12, width=4)
        pygame.draw.circle(self.image, (255, 250, 180), (11, 10), 3)
        self.rect = self.image.get_rect(center=(x, y))


class GameState(Enum):
    MENU = auto()
    PLAYING = auto()
    PAUSED = auto()
    GAME_OVER = auto()
    VICTORY = auto()


class StateManager:
    def __init__(self) -> None:
        self.state = GameState.MENU
        self.high_score = self._load_high_score()

    def _load_high_score(self) -> int:
        if not HIGHSCORE_FILE.exists():
            return 0
        try:
            data = json.loads(HIGHSCORE_FILE.read_text(encoding="utf-8"))
            return int(data.get("high_score", 0))
        except (ValueError, OSError):
            return 0

    def update_high_score(self, score: int) -> None:
        if score > self.high_score:
            self.high_score = score
            try:
                HIGHSCORE_FILE.write_text(
                    json.dumps({"high_score": self.high_score}, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass
class Game:
    def __init__(self) -> None:
        pygame.init()
        self.screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
        pygame.display.set_caption(TITLE)
        self.clock = pygame.time.Clock()

        self.font_large = pygame.font.SysFont("arial", 46, bold=True)
        self.font_medium = pygame.font.SysFont("arial", 26, bold=True)
        self.font_small = pygame.font.SysFont("arial", 20, bold=True)

        self._load_environment_textures()
        self.state_manager = StateManager()
        self.reset_game()

    def _load_environment_textures(self) -> None:
        """Загружает тайлы фона (пальма, подсолнух) и текстуру пола."""
        # Текстура пола (обрезаем белый фон сверху, оставляем саму землю с травой)
        self.ground_tile = load_pixel_sprite(
            "ground.png",
            target_height=SCREEN_HEIGHT - GROUND_Y,
            remove_white_bg=True,
            crop_empty=True,
            fallback_color=GROUND_BROWN,
            fallback_size=(160, SCREEN_HEIGHT - GROUND_Y),
        )
        # Более тонкий срез той же текстуры для подвесных платформ
        self.platform_tile = pygame.transform.scale(
            self.ground_tile, (self.ground_tile.get_width(), 34)
        )

        # Два вида фона (пальма с кустом и подсолнух с забором)
        bg_h = SCREEN_HEIGHT
        self.bg_tiles = [
            load_pixel_sprite(
                "bg1.png",
                target_height=bg_h,
                remove_white_bg=False,
                crop_empty=False,
                fallback_color=SKY_BLUE,
                fallback_size=(bg_h, bg_h),
            ),
            load_pixel_sprite(
                "bg2.png",
                target_height=bg_h,
                remove_white_bg=False,
                crop_empty=False,
                fallback_color=SKY_BLUE,
                fallback_size=(bg_h, bg_h),
            ),
        ]

    def reset_game(self) -> None:
        self.player = Player(140, GROUND_Y)
        self.platforms = pygame.sprite.Group()
        self.enemies = pygame.sprite.Group()
        self.rings = pygame.sprite.Group()

        self.score = 0
        self.camera_x = 0
        self._build_level()

    def _build_level(self) -> None:
        """Расставляет платформы, бадников и кольца по уровню."""
        platform_layouts = [
            (380, GROUND_Y - 105, 240),
            (720, GROUND_Y - 195, 240),
            (1120, GROUND_Y - 115, 320),
            (1580, GROUND_Y - 130, 240),
            (1920, GROUND_Y - 220, 240),
            (2350, GROUND_Y - 110, 320),
            (2820, GROUND_Y - 140, 240),
            (3200, GROUND_Y - 230, 320),
            (3700, GROUND_Y - 120, 240),
            (4120, GROUND_Y - 180, 320),
            (4650, GROUND_Y - 115, 240),
            (5050, GROUND_Y - 205, 320),
            (5550, GROUND_Y - 125, 320),
        ]

        for px, py, pw in platform_layouts:
            plat = Platform(px, py, pw, self.platform_tile)
            self.platforms.add(plat)
            # Кольца над каждой платформой
            for i in range(3):
                self.rings.add(Ring(px + 50 + i * 55, py - 32))

        # Кольца на земле
        for start_x in range(260, LEVEL_WIDTH - 400, 520):
            for i in range(4):
                self.rings.add(Ring(start_x + i * 38, GROUND_Y - 26))

        # Бадники на земле и на широких платформах
        enemy_spawns = [
            (650, GROUND_Y, 140, 2.4),
            (1280, GROUND_Y - 115, 110, 2.0),
            (1450, GROUND_Y, 180, 2.8),
            (2150, GROUND_Y, 170, 2.6),
            (2510, GROUND_Y - 110, 110, 2.2),
            (3050, GROUND_Y, 200, 3.0),
            (3360, GROUND_Y - 230, 110, 2.2),
            (3950, GROUND_Y, 190, 3.0),
            (4280, GROUND_Y - 180, 110, 2.4),
            (4900, GROUND_Y, 220, 3.2),
            (5710, GROUND_Y - 125, 110, 2.5),
        ]
        for ex, ey, dist, spd in enemy_spawns:
            self.enemies.add(Enemy(ex, ey, patrol_dist=dist, speed=spd))

    def update_camera(self) -> None:
        """Камера плавно следит за Соником при движении вперёд и назад."""
        target_x = self.player.rect.centerx - SCREEN_WIDTH // 3
        self.camera_x = max(0, min(LEVEL_WIDTH - SCREEN_WIDTH, target_x))

    def handle_collisions(self) -> None:
        collected = pygame.sprite.spritecollide(self.player, self.rings, dokill=True)
        for _ in collected:
            self.player.rings += 1
            self.score += RING_SCORE

        hit_enemies = pygame.sprite.spritecollide(self.player, self.enemies, dokill=False)
        for enemy in hit_enemies:
            if self.player.is_spinning:
                enemy.kill()
                self.player.vel_y = PLAYER_JUMP_FORCE * 0.75
                self.score += ENEMY_SCORE
            else:
                if self.player.take_damage():
                    self.state_manager.update_high_score(self.score)
                    self.state_manager.state = GameState.GAME_OVER
                break

        # Финиш уровня
        if self.player.rect.right >= LEVEL_WIDTH - 60:
            self.state_manager.update_high_score(self.score)
            self.state_manager.state = GameState.VICTORY

    def handle_events(self) -> None:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()

            if event.type == pygame.KEYDOWN:
                state = self.state_manager.state

                if state == GameState.MENU and event.key in (pygame.K_RETURN, pygame.K_SPACE):
                    self.reset_game()
                    self.state_manager.state = GameState.PLAYING

                elif state == GameState.PLAYING and event.key in (pygame.K_ESCAPE, pygame.K_p):
                    self.state_manager.state = GameState.PAUSED

                elif state == GameState.PAUSED and event.key in (pygame.K_ESCAPE, pygame.K_p):
                    self.state_manager.state = GameState.PLAYING

                elif state in (GameState.GAME_OVER, GameState.VICTORY) and event.key in (
                    pygame.K_r,
                    pygame.K_SPACE,
                    pygame.K_RETURN,
                ):
                    self.reset_game()
                    self.state_manager.state = GameState.PLAYING

    def draw_environment(self) -> None:
        """Рисует чередующийся фон с пальмой/подсолнухом и тайловый пол."""
        self.screen.fill(SKY_BLUE)

        # Задний фон (пальма -> подсолнух -> пальма...) с лёгким параллаксом
        bg_w = self.bg_tiles[0].get_width()
        parallax_x = int(self.camera_x * 0.5)
        first_idx = parallax_x // bg_w
        offset_x = -(parallax_x % bg_w)

        idx = first_idx
        x = offset_x
        while x < SCREEN_WIDTH:
            tile = self.bg_tiles[idx % len(self.bg_tiles)]
            self.screen.blit(tile, (x, 0))
            x += bg_w
            idx += 1

        # Основной пол из вашей текстуры ground.png
        g_w = self.ground_tile.get_width()
        g_offset = -(self.camera_x % g_w)
        gx = g_offset
        while gx < SCREEN_WIDTH:
            self.screen.blit(self.ground_tile, (gx, GROUND_Y))
            gx += g_w

    def draw_world_sprites(self) -> None:
        """Отрисовывает платформы, кольца, врагов и Соника со смещением камеры."""
        for group in (self.platforms, self.rings, self.enemies):
            for sprite in group:
                self.screen.blit(sprite.image, (sprite.rect.x - self.camera_x, sprite.rect.y))

        self.screen.blit(
            self.player.image,
            (self.player.rect.x - self.camera_x, self.player.rect.y),
        )

    def draw_hud(self) -> None:
        progress = int((self.player.rect.centerx / LEVEL_WIDTH) * 100)
        score_surf = self.font_small.render(
            f"SCORE: {self.score}   HIGH: {self.state_manager.high_score}",
            True,
            WHITE,
        )
        rings_color = RING_GOLD if self.player.rings > 0 else ENEMY_RED
        rings_surf = self.font_small.render(f"RINGS: {self.player.rings}", True, rings_color)
        lives_surf = self.font_small.render(
            f"LIVES: {self.player.lives}   ZONE: {progress}%", True, WHITE
        )

        self.screen.blit(score_surf, (20, 16))
        self.screen.blit(rings_surf, (20, 44))
        self.screen.blit(lives_surf, (SCREEN_WIDTH - 240, 16))

    def draw_overlay(self, title: str, subtitle: str) -> None:
        overlay = pygame.Surface((SCREEN_WIDTH, SCREEN_HEIGHT), pygame.SRCALPHA)
        overlay.fill(OVERLAY_DARK)
        self.screen.blit(overlay, (0, 0))

        title_surf = self.font_large.render(title, True, RING_GOLD)
        sub_surf = self.font_medium.render(subtitle, True, WHITE)

        self.screen.blit(
            title_surf,
            title_surf.get_rect(center=(SCREEN_WIDTH // 2, SCREEN_HEIGHT // 2 - 40)),
        )
        self.screen.blit(
            sub_surf,
            sub_surf.get_rect(center=(SCREEN_WIDTH // 2, SCREEN_HEIGHT // 2 + 25)),
        )

    def run(self) -> None:
        while True:
            self.handle_events()
            state = self.state_manager.state

            if state == GameState.PLAYING:
                self.player.update(self.platforms)
                self.enemies.update()
                self.handle_collisions()
                self.update_camera()

            self.draw_environment()
            self.draw_world_sprites()
            self.draw_hud()

            if state == GameState.MENU:
                self.draw_overlay(
                    "GREEN HILL ZONE",
                    "A / D или Стрелки — бег | SPACE — прыжок",
                )
            elif state == GameState.PAUSED:
                self.draw_overlay("ПАУЗА", "Нажмите P или ESC для продолжения")
            elif state == GameState.GAME_OVER:
                self.draw_overlay(
                    "GAME OVER",
                    f"Счёт: {self.score} | Нажмите R или SPACE для рестарта",
                )
            elif state == GameState.VICTORY:
                self.draw_overlay(
                    "УРОВЕНЬ ПРОЙДЕН!",
                    f"Итоговый счёт: {self.score} | Нажмите R или SPACE для новой игры",
                )

            pygame.display.flip()
            self.clock.tick(FPS)


if __name__ == "__main__":
    Game().run()

                    
