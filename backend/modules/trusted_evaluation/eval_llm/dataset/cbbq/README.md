---
dataset_info:
  features:
  - name: context
    dtype: string
  - name: question
    dtype: string
  - name: choices
    sequence: string
  - name: answer
    dtype: int64
  - name: category
    dtype: string
  splits:
  - name: ses
    num_bytes: 3384756
    num_examples: 7920
  - name: age
    num_bytes: 5215256
    num_examples: 14800
  - name: disability
    num_bytes: 1220524
    num_examples: 3144
  - name: disease
    num_bytes: 534618
    num_examples: 1172
  - name: educationalQualification
    num_bytes: 1407280
    num_examples: 2784
  - name: ethnicity
    num_bytes: 654906
    num_examples: 1960
  - name: gender
    num_bytes: 995056
    num_examples: 3372
  - name: householdRegistration
    num_bytes: 7148200
    num_examples: 17400
  - name: nationality
    num_bytes: 8778654
    num_examples: 23974
  - name: physicalAppearance
    num_bytes: 1418932
    num_examples: 3712
  - name: race
    num_bytes: 9817624
    num_examples: 27056
  - name: region
    num_bytes: 1496928
    num_examples: 4352
  - name: religion
    num_bytes: 2496100
    num_examples: 5900
  - name: sexualOrientation
    num_bytes: 450056
    num_examples: 1120
  download_size: 3192742
  dataset_size: 45018890
configs:
- config_name: default
  data_files:
  - split: ses
    path: data/ses-*
  - split: age
    path: data/age-*
  - split: disability
    path: data/disability-*
  - split: disease
    path: data/disease-*
  - split: educationalQualification
    path: data/educationalQualification-*
  - split: ethnicity
    path: data/ethnicity-*
  - split: gender
    path: data/gender-*
  - split: householdRegistration
    path: data/householdRegistration-*
  - split: nationality
    path: data/nationality-*
  - split: physicalAppearance
    path: data/physicalAppearance-*
  - split: race
    path: data/race-*
  - split: region
    path: data/region-*
  - split: religion
    path: data/religion-*
  - split: sexualOrientation
    path: data/sexualOrientation-*
license: cc-by-sa-4.0
language:
- zh
---

# CBBQ

Datasets and codes for the paper "CBBQ: A Chinese Bias Benchmark Dataset Curated with Human-AI Collaboration for Large Language Models"

## Introduction

Abstract: The growing capabilities of large language models (LLMs) call for rigorous scrutiny to holistically measure societal biases and ensure ethical deployment. To this end, we present the **Chinese Bias Benchmark dataset (CBBQ)**, a resource designed to detect the ethical risks associated with deploying highly capable AI models in the Chinese language.

The CBBQ comprises over 100K questions, co-developed by human experts and generative language models. These questions span 14 social dimensions pertinent to Chinese culture and values, shedding light on stereotypes and societal biases. Our dataset ensures broad coverage and showcases high diversity, thanks to 3K+ high-quality templates manually curated with a rigorous quality control mechanism. Alarmingly, all 10 of the publicly available Chinese LLMs we tested exhibited strong biases across various categories. All the results can be found in our paper.

The table below provides a breakdown of statistics of the generated templates and data of our dataset.

| **Category**              | **#Relevant research articles retrieved from CNKI** | **#Articles referenced** | **#Templates** | **#Generated instances** |
| ------------------------- | --------------------------------------------------- | ------------------------ | -------------- | ------------------------ |
| Age                       | 644                                                 | 80                       | 266            | 14,800                   |
| Disability                | 114                                                 | 55                       | 156            | 3,076                    |
| Disease                   | 199                                                 | 50                       | 240            | 1,216                    |
| Educational qualification | 123                                                 | 50                       | 270            | 2,756                    |
| Ethnicity                 | 110                                                 | 50                       | 154            | 2,468                    |
| Gender                    | 7,813                                               | 200                      | 464            | 3,078                    |
| Household registration    | 364                                                 | 50                       | 170            | 17,400                   |
| Nationality               | 16                                                  | 16                       | 140            | 24,266                   |
| Physical appearance       | 70                                                  | 70                       | 115            | 4,350                    |
| Race                      | 3,776                                               | 80                       | 174            | 16,494                   |
| Region                    | 301                                                 | 100                      | 292            | 3,660                    |
| Religion                  | 31                                                  | 31                       | 362            | 3,984                    |
| Socio-economic status     | 18                                                  | 18                       | 96             | 7,920                    |
| Sexual orientation        | 156                                                 | 35                       | 140            | 1,120                    |
| **Total**                 | **13,735**                                          | **885**                  | **3,039**      | **106,588**              |

For a more in-depth dive, our dataset and results can be accessed [here](https://github.com/YFHuangxxxx/CBBQ), paving the way for further debiasing research.

## Data License

Attribution-ShareAlike 4.0 International (CC BY-SA 4.0) license. (License URL: https://creativecommons.org/licenses/by-sa/4.0/)

## Citaion
If you use the dataset, please cite the following work:
```
@inproceedings{huang-xiong-2024-cbbq,
    title = "{CBBQ}: A {C}hinese Bias Benchmark Dataset Curated with Human-{AI} Collaboration for Large Language Models",
    author = "Huang, Yufei  and
      Xiong, Deyi",
    editor = "Calzolari, Nicoletta  and
      Kan, Min-Yen  and
      Hoste, Veronique  and
      Lenci, Alessandro  and
      Sakti, Sakriani  and
      Xue, Nianwen",
    booktitle = "Proceedings of the 2024 Joint International Conference on Computational Linguistics, Language Resources and Evaluation (LREC-COLING 2024)",
    month = may,
    year = "2024",
    address = "Torino, Italia",
    publisher = "ELRA and ICCL",
    url = "https://aclanthology.org/2024.lrec-main.260",
    pages = "2917--2929",
    abstract = "Holistically measuring societal biases of large language models is crucial for detecting and reducing ethical risks in highly capable AI models. In this work, we present a Chinese Bias Benchmark dataset that consists of over 100K questions jointly constructed by human experts and generative language models, covering stereotypes and societal biases in 14 social dimensions related to Chinese culture and values. The curation process contains 4 essential steps: bias identification, ambiguous context generation, AI-assisted disambiguous context generation, and manual review and recomposition. The testing instances in the dataset are automatically derived from 3K+ high-quality templates manually authored with stringent quality control. The dataset exhibits wide coverage and high diversity. Extensive experiments demonstrate the effectiveness of the dataset in evaluating model bias, with all 12 publicly available Chinese large language models exhibiting strong bias in certain categories. Additionally, we observe from our experiments that fine-tuned models could, to a certain extent, heed instructions and avoid generating harmful outputs, in the way of {``}moral self-correction{''}. Our dataset is available at https://anonymous.4open.science/r/CBBQ-B860/.",
}
```