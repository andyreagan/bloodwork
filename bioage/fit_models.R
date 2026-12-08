#!/usr/bin/env Rscript
# Fit the mortality models behind bioage.html and write them to models.json,
# so the page can be built with Python alone.  Run by hand when the models
# change; the output is committed.
#
#   Rscript bioage/fit_models.R
#
# Training data: NHANES III (1988-94) adults with the nine PhenoAge blood
# markers, followed for mortality through 2015.  It is built by
# ~/projects/2024/12-NHANES (research_agents/phenoage_train_2015.csv).
#
# Two models, both Cox proportional hazards on the same ten inputs plus sex:
#   gam     smooth term per input (mgcv, cox.ph family, REML): the GAM from
#           12-NHANES/src/phenoage/analysis/gam_analysis.R
#   linear  one coefficient per input (survival::coxph): the PhenoAge form
#
# For each model the file holds the fitted effect of every input on a grid,
# N_DRAWS draws of the same from the approximate posterior of the
# coefficients (multivariate normal around the estimate), and the "peer
# curve": log of the mean relative hazard among men of each age in the
# training data.  A man's hazard ratio against peers is exp(lp - peer(age)),
# and his biological age is the age whose peer value equals his lp.
suppressPackageStartupMessages({library(mgcv); library(survival); library(jsonlite)})
set.seed(1)
N_DRAWS <- 200
N_GRID <- 60
TRAIN <- path.expand("~/projects/2024/12-NHANES/research_agents/phenoage_train_2015.csv")
FEATURES <- c("albumin_gL", "creat_umol", "glucose_mmol", "lncrp", "lymph", "mcv", "rdw", "alp", "wbc", "age")

train <- read.csv(TRAIN)
train$sex <- ifelse(train$HSSEX == 2, 1, 0)          # 0 = male
train <- train[complete.cases(train[, c(FEATURES, "sex", "time", "event")]), ]
train$time_yr <- train$time / 12
men <- train$sex == 0
cat("n =", nrow(train), " deaths =", sum(train$event), " men =", sum(men), "\n")

grids <- lapply(FEATURES, function(f) seq(min(train[[f]]), max(train[[f]]), length.out = N_GRID))
names(grids) <- FEATURES
AGES <- 20:84

# log mean exp(lp) among men by age: quadratic in age through 5-year bins
peer_curve <- function(lp) {
  bins <- cut(train$age[men], seq(20, 85, 5), right = FALSE)
  lm_ <- tapply(lp[men], bins, function(v) max(v) + log(mean(exp(v - max(v)))))
  mid <- seq(22.5, 82.5, 5)
  n <- as.numeric(table(bins))
  fit <- lm(lm_ ~ mid + I(mid^2), weights = n)
  as.numeric(coef(fit))                      # a + b*age + c*age^2
}
mvn <- function(mu, V, n) {
  L <- t(chol(V + diag(1e-10, nrow(V))))
  t(mu + L %*% matrix(rnorm(length(mu) * n), ncol = n))
}

# ── GAM ───────────────────────────────────────────────────────────────────
gam_fit <- gam(time_yr ~ s(albumin_gL, k = 10) + s(creat_umol, k = 10) + s(glucose_mmol, k = 10) +
                 s(lncrp, k = 10) + s(lymph, k = 10) + s(mcv, k = 10) + s(rdw, k = 10) +
                 s(alp, k = 10) + s(wbc, k = 10) + s(age, k = 20) + sex,
               family = cox.ph(), data = train, weights = event, method = "REML")
X <- predict(gam_fit, type = "lpmatrix")
beta <- coef(gam_fit)
B <- mvn(beta, vcov(gam_fit), N_DRAWS)        # N_DRAWS x p
gam_c <- concordance(Surv(train$time, train$event) ~ I(-as.numeric(X %*% beta)))$concordance
cat("GAM C-index", round(gam_c, 4), "\n")

term_effects <- function(f) {
  nd <- as.data.frame(lapply(train[1, c(FEATURES, "sex", "time_yr")], function(v) rep(v, N_GRID)))
  nd[[f]] <- grids[[f]]
  Xg <- predict(gam_fit, newdata = nd, type = "lpmatrix")
  cols <- grep(paste0("s(", f, ")"), colnames(Xg), fixed = TRUE)
  list(x = signif(grids[[f]], 6),
       fit = signif(as.numeric(Xg[, cols] %*% beta[cols]), 6),
       draws = signif(B[, cols] %*% t(Xg[, cols]), 5))   # N_DRAWS x N_GRID
}
gam_terms <- lapply(FEATURES, term_effects); names(gam_terms) <- FEATURES
gam_out <- list(
  kind = "gam", c_index = gam_c, terms = gam_terms,
  peer = peer_curve(as.numeric(X %*% beta)),
  peer_draws = t(apply(B, 1, function(b) peer_curve(as.numeric(X %*% b)))),
  edf = as.list(setNames(round(summary(gam_fit)$s.table[, "edf"], 2), FEATURES)))

# ── Linear Cox ────────────────────────────────────────────────────────────
cox <- coxph(as.formula(paste("Surv(time_yr, event) ~", paste(c(FEATURES, "sex"), collapse = " + "))), data = train)
cb <- coef(cox)
CB <- mvn(cb, vcov(cox), N_DRAWS)
Xl <- as.matrix(train[, c(FEATURES, "sex")])
lin_out <- list(
  kind = "linear", c_index = as.numeric(cox$concordance["concordance"]),
  coef = as.list(cb[FEATURES]), coef_draws = CB[, FEATURES],
  peer = peer_curve(as.numeric(Xl %*% cb)),
  peer_draws = t(apply(CB, 1, function(b) peer_curve(as.numeric(Xl %*% b)))))
cat("Linear C-index", round(lin_out$c_index, 4), "\n")

ranges <- lapply(FEATURES, function(f) as.numeric(quantile(train[[f]], c(0, .01, .5, .99, 1))))
names(ranges) <- FEATURES
out <- list(
  trained = as.character(Sys.Date()), n = nrow(train), deaths = sum(train$event),
  n_men = sum(men), features = FEATURES, ranges = ranges,
  median_men = as.list(sapply(FEATURES, function(f) median(train[[f]][men]))),
  gam = gam_out, linear = lin_out)
args <- commandArgs(trailingOnly = FALSE)
here <- dirname(sub("--file=", "", args[grep("--file=", args)]))
write_json(out, file.path(here, "models.json"), auto_unbox = TRUE, digits = NA)
cat("wrote", file.path(here, "models.json"), "\n")
