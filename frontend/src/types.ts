export interface ProductSummary {
  id: string;
  title: string;
  brand: string | null;
  price: number;
  average_rating: number | null;
  rating_count: number | null;
  category: string;
  subcategory: string | null;
  image_url: string;
  thumb_url: string | null;
}

export interface ProductIssue {
  tag: string;
  label: string;
  mentions: number;
  reviews_seen: number;
  share: number;
}

export interface ProductImage {
  thumb: string | null;
  large: string | null;
  hi_res: string | null;
}

export interface ProductDetail extends ProductSummary {
  category_path: string;
  description: string | null;
  features: string[];
  details: Record<string, unknown>;
  images: ProductImage[];
  issues: ProductIssue[];
}

export interface ProductPage {
  items: ProductSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface Review {
  id: number;
  rating: number;
  title: string | null;
  text: string;
  helpful_votes: number;
  verified_purchase: boolean;
  created_at: string | null;
}

export interface Issue {
  tag: string;
  label: string;
  description: string;
}

export interface Category {
  name: string;
  count: number;
  subcategories: { name: string; count: number }[];
}

export interface CartItem {
  product: ProductSummary;
  quantity: number;
  line_total: number;
}

export interface Cart {
  items: CartItem[];
  item_count: number;
  total: number;
}
