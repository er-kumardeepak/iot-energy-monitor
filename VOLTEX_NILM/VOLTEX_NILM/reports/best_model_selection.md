# Stage 10 - model selection

Selected: **xgboost**

```
        model  cls_accuracy  cls_macro_f1  power_mae_w  infer_latency_classifier_ms  model_size_bytes
random_forest      0.461504      0.513583     4.001258                    73.654924         115496059
      xgboost      0.567935      0.617066     4.162115                     1.379404           3644867
```

Criterion: macro-F1 on devices never seen in training, then power R2,
then single-row inference latency (Raspberry Pi 4 target).
