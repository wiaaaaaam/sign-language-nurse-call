import json
import matplotlib

matplotlib.use("Agg")   # save plots to files without opening windows
import matplotlib.pyplot as plt
import numpy as np
from sklearn.metrics import (ConfusionMatrixDisplay, accuracy_score,
                             classification_report, confusion_matrix)
from sklearn.model_selection import train_test_split
from tensorflow import keras

from config import DATA_DIR, MODELS_DIR, ROOT, SEQUENCE_LENGTH, SIGN_MODEL, SIGNS
from landmarks import NUM_FEATURES

LABELS_FILE = MODELS_DIR / "labels.json"
RESULTS_DIR = ROOT / "results"
SEED = 42


def load_data():
    X, y = [], []
    print("Loading recordings:")
    for label, sign in enumerate(SIGNS):
        files = sorted((DATA_DIR / sign).glob("*.npy"))
        if not files:
            raise SystemExit(f"No recordings found for '{sign}'. "
                             f"Record it first:  python src/collect_data.py --sign {sign}")
        loaded = 0
        for f in files:
            seq = np.load(f)
            if seq.shape != (SEQUENCE_LENGTH, NUM_FEATURES):
                print(f"  skipping {sign}/{f.name} (unexpected shape {seq.shape})")
                continue
            X.append(seq)
            y.append(label)
            loaded += 1
        print(f"  {sign:<10} {loaded} recordings")
    return np.array(X, dtype=np.float32), np.array(y)


def build_model(num_classes):
    model = keras.Sequential([
        keras.Input(shape=(SEQUENCE_LENGTH, NUM_FEATURES)),
        keras.layers.Masking(mask_value=0.0),   # ignore frames where nothing was detected
        keras.layers.LSTM(64, return_sequences=True),
        keras.layers.Dropout(0.3),
        keras.layers.LSTM(64),
        keras.layers.Dropout(0.3),
        keras.layers.Dense(32, activation="relu"),
        keras.layers.Dense(num_classes, activation="softmax"),
    ])
    model.compile(optimizer=keras.optimizers.Adam(learning_rate=1e-3),
                  loss="sparse_categorical_crossentropy",
                  metrics=["accuracy"])
    return model


def save_history_plot(history, path):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4))
    for ax, metric, title in ((ax1, "accuracy", "Accuracy"), (ax2, "loss", "Loss")):
        ax.plot(history.history[metric], label="Training")
        ax.plot(history.history[f"val_{metric}"], label="Validation")
        ax.set_title(title)
        ax.set_xlabel("Epoch")
        ax.grid(alpha=0.3)
        ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def save_confusion_plot(y_true, y_pred, path):
    cm = confusion_matrix(y_true, y_pred, labels=range(len(SIGNS)))
    fig, ax = plt.subplots(figsize=(6, 5))
    ConfusionMatrixDisplay(cm, display_labels=SIGNS).plot(ax=ax, cmap="Blues", colorbar=False)
    ax.set_title("Confusion matrix (test set)")
    ax.set_xlabel("Predicted sign")
    ax.set_ylabel("Actual sign")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    keras.utils.set_random_seed(SEED)
    X, y = load_data()

    # 70% train, 15% validation (decides when to stop), 15% test (final honest score)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.15, stratify=y, random_state=SEED)
    X_train, X_val, y_train, y_val = train_test_split(
        X_train, y_train, test_size=0.15 / 0.85, stratify=y_train, random_state=SEED)
    print(f"\nTrain: {len(X_train)}   Validation: {len(X_val)}   Test: {len(X_test)}\n")

    model = build_model(len(SIGNS))
    early_stop = keras.callbacks.EarlyStopping(
        monitor="val_loss", patience=25, restore_best_weights=True)

    history = model.fit(
        X_train, y_train,
        validation_data=(X_val, y_val),
        epochs=300,
        batch_size=16,
        callbacks=[early_stop],
        verbose=2,
    )

    # Final evaluation on the test set
    y_pred = np.argmax(model.predict(X_test, verbose=0), axis=1)
    acc = accuracy_score(y_test, y_pred)
    report = classification_report(y_test, y_pred, labels=range(len(SIGNS)),
                                   target_names=SIGNS, digits=3, zero_division=0)
    print(f"\nTest accuracy: {acc:.1%}\n")
    print(report)

    # Save everything
    MODELS_DIR.mkdir(exist_ok=True)
    RESULTS_DIR.mkdir(exist_ok=True)
    model.save(SIGN_MODEL)
    LABELS_FILE.write_text(json.dumps(SIGNS, indent=2))
    save_history_plot(history, RESULTS_DIR / "training_history.png")
    save_confusion_plot(y_test, y_pred, RESULTS_DIR / "confusion_matrix.png")
    (RESULTS_DIR / "report.txt").write_text(f"Test accuracy: {acc:.1%}\n\n{report}")

    print(f"Saved model to   {SIGN_MODEL}")
    print(f"Saved results to {RESULTS_DIR}")


if __name__ == "__main__":
    main()