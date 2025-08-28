DDL_SQLITE = {
  "polls": """
  CREATE TABLE IF NOT EXISTS polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    question TEXT NOT NULL,
    options TEXT NOT NULL,
    anonymous INTEGER NOT NULL,
    closes_at TEXT NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER
  )
  """,
  "votes": """
  CREATE TABLE IF NOT EXISTS votes (
    poll_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    option_index INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (poll_id, user_id)
  )
  """,
  "guild_settings": """
    CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    close_role_ids TEXT NOT NULL DEFAULT ''
  )
  """,
}

DDL_MYSQL = {
  "polls": """
    CREATE TABLE IF NOT EXISTS polls (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT NULL,
    question TEXT NOT NULL,
    options TEXT NOT NULL,
    anonymous TINYINT(1) NOT NULL,
    closes_at DATETIME(6) NOT NULL,
    closed TINYINT(1) NOT NULL DEFAULT 0,
    created_by BIGINT NOT NULL,
    KEY idx_closed_closesat (closed, closes_at)
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
  """,
  "votes": """
    CREATE TABLE IF NOT EXISTS votes (
    poll_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    option_index INT NOT NULL,
    created_at DATETIME(6) NOT NULL,
    PRIMARY KEY (poll_id, user_id),
    CONSTRAINT fk_votes_poll FOREIGN KEY (poll_id) REFERENCES polls(id) ON DELETE CASCADE
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
  """,
  "guild_settings": """
    CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id BIGINT PRIMARY KEY,
    close_role_ids TEXT NOT NULL
  ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
  """,
}