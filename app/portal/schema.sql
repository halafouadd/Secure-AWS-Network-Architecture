-- Branch Services Portal schema (MySQL 8.0, database depi_app).
-- Safe to run more than once: both app hosts run it at first boot.

CREATE TABLE IF NOT EXISTS branch (
    branch_id    INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    name         VARCHAR(80) NOT NULL UNIQUE,
    site_type    ENUM('cloud', 'on_prem') NOT NULL,
    network_cidr VARCHAR(18) NOT NULL,
    created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS app_user (
    user_id    INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    branch_id  INT UNSIGNED NOT NULL,
    full_name  VARCHAR(100) NOT NULL,
    email      VARCHAR(120) NOT NULL UNIQUE,
    role       ENUM('staff', 'it_admin') NOT NULL DEFAULT 'staff',
    is_active  TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_user_branch FOREIGN KEY (branch_id) REFERENCES branch (branch_id)
);

CREATE TABLE IF NOT EXISTS service_request (
    request_id  INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    branch_id   INT UNSIGNED NOT NULL,
    created_by  INT UNSIGNED NOT NULL,
    assigned_to INT UNSIGNED NULL,
    title       VARCHAR(120) NOT NULL,
    description TEXT NULL,
    priority    ENUM('low', 'medium', 'high') NOT NULL DEFAULT 'medium',
    status      ENUM('open', 'in_progress', 'resolved', 'closed', 'rejected') NOT NULL DEFAULT 'open',
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_request_branch (branch_id),
    INDEX idx_request_status (status, updated_at),
    CONSTRAINT fk_request_branch   FOREIGN KEY (branch_id)   REFERENCES branch (branch_id),
    CONSTRAINT fk_request_creator  FOREIGN KEY (created_by)  REFERENCES app_user (user_id),
    CONSTRAINT fk_request_assignee FOREIGN KEY (assigned_to) REFERENCES app_user (user_id)
);

CREATE TABLE IF NOT EXISTS request_event (
    event_id    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    request_id  INT UNSIGNED NOT NULL,
    actor_id    INT UNSIGNED NULL,
    from_status ENUM('open', 'in_progress', 'resolved', 'closed', 'rejected') NOT NULL,
    to_status   ENUM('open', 'in_progress', 'resolved', 'closed', 'rejected') NOT NULL,
    note        VARCHAR(255) NULL,
    event_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_event_request (request_id),
    CONSTRAINT fk_event_request FOREIGN KEY (request_id) REFERENCES service_request (request_id) ON DELETE CASCADE,
    CONSTRAINT fk_event_actor   FOREIGN KEY (actor_id)   REFERENCES app_user (user_id)
);

-- Test data only. No real personal data is used in this project.
INSERT IGNORE INTO branch (branch_id, name, site_type, network_cidr) VALUES
    (1, 'Cairo HQ (cloud)', 'cloud', '10.0.0.0/16'),
    (2, 'Smart Village office', 'on_prem', '172.16.0.0/16'),
    (3, 'Dev and test', 'cloud', '10.2.0.0/16');

INSERT IGNORE INTO app_user (user_id, branch_id, full_name, email, role) VALUES
    (1, 1, 'Portal User', 'portal.user@example.com', 'staff'),
    (2, 1, 'IT Admin', 'it.admin@example.com', 'it_admin');
